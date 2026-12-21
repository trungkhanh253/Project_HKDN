"""Optional local inference. Never downloads weights at service startup."""
from dataclasses import dataclass
import hashlib
from pathlib import Path
from threading import Lock
import logging

import cv2
import numpy as np
import onnxruntime as ort

from ..catalog import MESH

MASK_URL = "https://raw.githubusercontent.com/AIZOOTech/FaceMaskDetection/master/models/face_mask_detection."
CLIP_URL = "https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/6b7c523703ae26e39be4b03774966f8571c7f523/"
ASSETS = {
    "tokenizer.json": (CLIP_URL+"tokenizer.json",
                       "f7f3b7af117d467b58374797691a6438d3e6b9e9cef800dfd5dced7f697a90cd"),
    "vision_model_quantized.onnx": (CLIP_URL+"onnx/vision_model_quantized.onnx",
                                    "583fd1110a514667812fee7d684952aaf82a99b959760c8d7dca7e0ab9839299"),
    "text_model_quantized.onnx": (CLIP_URL+"onnx/text_model_quantized.onnx",
                                  "73baab855d406190da9faa498cfedf65f15cf309f4cc7385b7b032e6d08e5c3a"),
    "mask.prototxt": (MASK_URL+"prototxt", "8de363802d3557f3d9ff7e72dd61eead60f5e9e145bb962d7979b99ff85d4212"),
    "mask.caffemodel": (MASK_URL+"caffemodel", "3c2e89cffdc9459a69dd5c2e4c1ca263e6488a56a5a37d81ca2ff32344fbf740"),
    "landmarker.task": (
        "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task",
        "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff"),
    "mn3.onnx": (
        "https://storage.openvinotoolkit.org/repositories/open_model_zoo/public/2022.1/anti-spoof-mn3/anti-spoof-mn3.onnx",
        "C4C99AF04603B62D7E44F6F4DAEB33E0DAECCC696008C0B1D62F6F5CEBBB3262".lower()),
}


def checked(path, name):
    data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != ASSETS[name][1]:
        raise ValueError("Invalid model checksum")
    return data


class Landmarker:
    def __init__(self, data):
        import mediapipe as mp
        self.mp = mp
        self.lock = Lock()
        vision = mp.tasks.vision
        opts = vision.FaceLandmarkerOptions(
            base_options=mp.tasks.BaseOptions(model_asset_buffer=data),
            num_faces=2, output_face_blendshapes=True)
        self.model = vision.FaceLandmarker.create_from_options(opts)

    def __call__(self, face):
        frame = self.mp.Image(image_format=self.mp.ImageFormat.SRGB,
                              data=cv2.cvtColor(face, cv2.COLOR_BGR2RGB))
        with self.lock:
            result = self.model.detect(frame)
        if len(result.face_blendshapes) != 1:
            return {}
        scores = {s.category_name: s.score for s in result.face_blendshapes[0]}
        if not all(0 <= x <= 1 for x in scores.values()):
            raise ValueError("Invalid blendshapes")
        left, right = scores["eyeBlinkLeft"], scores["eyeBlinkRight"]
        gaze = max(min(scores["eyeLook"+a+"Left"], scores["eyeLook"+b+"Right"])
                   for a, b in (("In","Out"),("Out","In"),("Up","Up"),("Down","Down")))
        return dict(closed=min(left, right), wink=abs(left-right), open=scores["jawOpen"],
                    smile=max(scores["mouthSmileLeft"], scores["mouthSmileRight"]),
                    squint=min(scores["eyeSquintLeft"], scores["eyeSquintRight"]),
                    gaze=gaze)


class Mask:
    """AIZOO SSD on an isolated face. Require confident evidence of either class."""
    def __init__(self, directory):
        files = [np.frombuffer(checked(Path(directory)/name, name), np.uint8)
                 for name in ("mask.prototxt", "mask.caffemodel")]
        self.model = cv2.dnn.readNetFromCaffe(*files)
        self.lock = Lock()

    def __call__(self, face):
        h, w = face.shape[:2]
        frame = cv2.copyMakeBorder(face, h//3, h//3, w//3, w//3, cv2.BORDER_CONSTANT)
        tensor = cv2.dnn.blobFromImage(frame, 1/255, (260,260), swapRB=True)
        with self.lock:
            self.model.setInput(tensor)
            scores = self.model.forward("cls_branch_concat")
        if scores.shape != (1,5972,2) or not np.all((scores >= 0) & (scores <= 1)):
            raise ValueError("Invalid mask confidence")
        mask, bare = map(float, scores[0].max(axis=0))
        if max(mask, bare) < .5 or min(mask, bare) >= .5:
            return {}
        return {"mask": mask if mask >= bare else 1-bare}


class AntiSpoof:
    def __init__(self, data):
        self.model = ort.InferenceSession(data, providers=["CPUExecutionProvider"])

    def __call__(self, face):
        rgb = cv2.resize(face, (128, 128))[:, :, ::-1]
        x = (rgb - np.array([151.2405,119.595,107.8395])) / [63.0105,56.457,55.0035]
        tensor = x.transpose(2, 0, 1)[None].astype(np.float32)
        out, = self.model.run(None, {self.model.get_inputs()[0].name: tensor})
        if out.shape != (1, 2) or not np.isclose(out.sum(), 1) or not np.all((out >= 0) & (out <= 1)):
            raise ValueError("Invalid anti-spoof probabilities")
        return {"spoof": float(out[0, 1])}


@dataclass
class Shared:
    runner: object
    low: float
    high: float


def builtins(cfg):
    models = {}
    for path, name, factory, keys in (
            (cfg.mesh_path, "landmarker.task", Landmarker, MESH),
            (cfg.pad_path, "mn3.onnx", AntiSpoof, ("spoof",))):
        if not path:
            continue
        try:
            runner = factory(checked(path, name))
        except Exception:
            logging.getLogger(__name__).error("Model unavailable: %s", name)
            continue
        for key in keys:
            high = cfg.thresholds.get(key, .85 if key == "spoof" else .7)
            models[key] = Shared(runner, high * .5, high)
    if cfg.mask_dir:
        try:
            high = cfg.thresholds.get("mask", .8)
            models["mask"] = Shared(Mask(cfg.mask_dir), round(1-high, 8) if high > .5 else high/2, high)
        except Exception:
            logging.getLogger(__name__).error("Mask model unavailable")
    if cfg.portrait_dir:
        from .portrait import Portrait, EDIT_GROUPS
        try:
            portrait = Portrait(cfg.portrait_dir, checked, cfg.screen_edits, cfg.screen_occlusion)
            if cfg.screen_occlusion:
                models["occlusion"] = Shared(portrait, .509, .513)
            models["portrait"] = Shared(portrait, cfg.portrait_low, cfg.portrait_high)
            if cfg.screen_edits:
                for key in EDIT_GROUPS:
                    low, high = (.511, .516) if key == "synthetic" else (.507, .512)
                    models[key] = Shared(portrait, low, high)
        except Exception:
            logging.getLogger(__name__).error("Portrait model unavailable")
    return models

