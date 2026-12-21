"""Local zero-shot content screening. A semantic margin is not a liveness score."""
import json
from pathlib import Path

import numpy as np
import cv2
import onnxruntime as ort
from PIL import Image

POSITIVE = (
    "a photograph of a real person looking at the camera",
    "a portrait photo of a person",
    "a selfie of a real person",
    "a close up photo of a human face",
)
ALTERNATIVES = (
    "a photo of a museum reconstruction of a prehistoric human",
    "a realistic sculpture of a neanderthal in a museum",
    "a close up photo of a wax figure",
    "a photo of a statue or a sculpted bust",
    "a photo of a mannequin head",
    "a close up photo of a doll",
    "a photograph of an animal face",
    "a photo of an ape or monkey",
    "a cartoon drawing of a face",
    "a digital rendering of a computer game character",
    "a photo of a silicone halloween mask",
)


PAINT = (
    "a photo of a person with theatrical face paint",
    "a person with skull makeup painted on their face",
    "a person with colorful carnival face paint",
)
COVER = (
    "a photo of a person wearing a surgical face mask",
    "a person wearing a cloth mask over the mouth and nose",
)

# Refine a failed check only. The competing groups prevent forcing a label.
GROUPS = {
    "STATUE_DETECTED": ALTERNATIVES[:4],
    "ANIMAL_DETECTED": ALTERNATIVES[6:8] + ("a photo of a dog", "a photo of a cat"),
    "CARTOON_DETECTED": ALTERNATIVES[8:10],
    "PROSTHETIC_REVIEW": (ALTERNATIVES[10], "a person wearing a realistic rubber face mask"),
    "FACE_PAINT_DETECTED": PAINT + ("a person wearing scary bloody halloween face paint",
                                    "a person with white face paint and black eyes and bloody lips"),
    "HEAVY_MAKEUP": ("a portrait with heavy cosmetic makeup and dramatic eyeshadow",
                     "a face with excessive makeup and thick lipstick"),
    "other": ALTERNATIVES[4:6] + COVER + ("a landscape", "a photo of an object",
                                         "a person seen from behind", "a blank image"),
}


OCCLUSIONS = {
    "CLOTH_OCCLUSION": ("a person hiding their nose and mouth under a blanket with only eyes visible",
                        "a scarf or towel pulled up over the lower half of the face",
                        "a person pulling a sweater over their mouth and nose"),
    "HAND_OCCLUSION": ("a hand covering the face", "fingers covering the eyes or mouth"),
    "HAIR_OCCLUSION": ("hair covering the eyes and hiding the face",),
    "OBJECT_OCCLUSION": ("a phone blocking the face in a mirror selfie",
                         "a cup covering the mouth and nose", "a book hiding half of the face"),
    "EYEWEAR_OCCLUSION": ("eyes hidden behind opaque dark sunglasses",),
    "HEADWEAR_OCCLUSION": ("hat pulled down over the eyes hiding the eyes",),
    "MASK_DETECTED": COVER,
}
VISIBLE = ("a clear portrait with both eyes nose and mouth fully visible",
           "a face with clear eyeglasses and visible eyes", "a person with hands next to their face")


def lower_face_barrier(face):
    """A broad edge followed by a low-texture region across the mouth."""
    if min(face.shape[:2]) < 64:
        return False
    gray = cv2.cvtColor(cv2.resize(face, (112, 112), interpolation=cv2.INTER_AREA),
                        cv2.COLOR_BGR2GRAY).astype(np.float32)
    steps = np.abs(gray[4:, 8:-8] - gray[:-4, 8:-8])
    # Allow a slightly sloping boundary. Exclude the chin and background.
    edges = cv2.dilate(steps, np.ones((7, 1), np.uint8))
    for y in range(42, 79):
        # A solid overlay can be very close in brightness to the skin.
        if (gray[y+4:y+20, 12:-12].std() < 2 and gray[y-12:y, 12:-12].std() > 10
                and (edges[y] > 10).mean() > .65):
            return True
        if (edges[y] > 30).mean() < .78:
            continue
        below = gray[y+8:y+24, 12:-12]
        if np.percentile(np.abs(np.diff(below, axis=1)), 90) < 7:
            return True
    return False


def cover_scores(scores, baseline):
    first, second = sorted(scores, key=scores.get, reverse=True)[:2]
    margin = scores[first] - baseline
    label = first if scores[first] - scores[second] >= .012 else "FACE_OCCLUDED"
    return {"occlusion": float(.5 + margin/4), "cover_type": label}


EDIT_GROUPS = {
    "composite": ("a face split vertically into two different halves",
                  "half young half old face split down the middle",
                  "a collage of two different faces joined down the center"),
    "manipulation": ("a digitally altered face with distorted facial features",
                     "a heavily photoshopped face with an extreme beauty filter",
                     "a digitally manipulated face swap with visible artifacts"),
    "synthetic": ("a photorealistic ai generated human face",
                  "a synthetic human portrait made with generative ai",
                  "a realistic computer generated human face with artificial skin"),
}


def split_seam(face):
    """Fraction of rows with a sharp, locally isolated central vertical step."""
    h, w = face.shape[:2]
    if min(h, w) < 96:
        return 0.
    strip = face[h//8:7*h//8, int(.35*w):int(.65*w)]
    if h > 640:
        strip = cv2.resize(strip, (strip.shape[1], 480), interpolation=cv2.INTER_AREA)
    diff = np.abs(np.diff(strip.astype(np.float32), axis=1)).mean(axis=2)
    baseline = np.median(diff, axis=1, keepdims=True)
    sharp = diff > np.maximum(9., 3 * baseline)
    return float(sharp.mean(axis=0).max())


def edit_scores(similarities, human):
    # Scaled cosine margins against non-edit prompts, not probabilities.
    return {name: float(.5 + (score-human)/4)
            for name, score in similarities.items()}


def subtype(scores):
    # Cosine margins, not probabilities. Abstain on weak or competing signals.
    best, second = sorted(scores, key=scores.get, reverse=True)[:2]
    if (best in GROUPS and best != "other" and scores[best] >= .20
            and scores[best] - scores["human"] >= .028
            and scores[best] - scores[second] >= .01):
        return best


def tokenize(prompts, tokenizer):
    # Fixed lowercase ASCII prompts only. Use the exact BPE merge order from the pinned file.
    model = tokenizer["model"]
    vocab = model["vocab"]
    ranks = {tuple(pair.split()): i for i, pair in enumerate(model["merges"])}
    ids = np.full((len(prompts), 77), vocab["<|endoftext|>"], dtype=np.int64)
    ids[:, 0] = vocab["<|startoftext|>"]
    for row, prompt in enumerate(prompts):
        tokens = []
        for word in prompt.split():
            symbols = [*word[:-1], word[-1] + "</w>"]
            while len(symbols) > 1:
                pairs = list(zip(symbols, symbols[1:]))
                index = min(range(len(pairs)), key=lambda i: ranks.get(pairs[i], float("inf")))
                if pairs[index] not in ranks:
                    break
                symbols[index:index+2] = ["".join(pairs[index])]
            tokens.extend(vocab[s] for s in symbols)
        ids[row, 1:1+len(tokens)] = tokens
    return ids


def unit(vectors):
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    if not np.isfinite(norms).all() or (norms < 1e-8).any():
        raise ValueError("Invalid CLIP embedding")
    return vectors / norms


class Portrait:
    def __init__(self, directory, checked, screen_edits=False, screen_occlusion=False):
        def asset(name):
            return checked(Path(directory)/name, name)

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2

        def load(name):
            return ort.InferenceSession(asset(name), sess_options=opts, providers=["CPUExecutionProvider"])

        tokenizer = json.loads(asset("tokenizer.json"))
        ids = tokenize(POSITIVE + ALTERNATIVES, tokenizer)
        text = load("text_model_quantized.onnx")
        self.labels = unit(text.run(["text_embeds"], {"input_ids": ids})[0])
        extra = tokenize(PAINT + COVER, tokenizer)
        self.extra_labels = unit(text.run(["text_embeds"], {"input_ids": extra})[0])
        self.groups = {**GROUPS, **EDIT_GROUPS} if screen_edits else GROUPS
        if screen_occlusion:
            self.groups = {**self.groups, **OCCLUSIONS, "visible": VISIBLE}
        prompts = tuple(p for group in self.groups.values() for p in group)
        self.categories = unit(text.run(["text_embeds"], {"input_ids": tokenize(prompts, tokenizer)})[0])
        self.encoder = load("vision_model_quantized.onnx")

    def __call__(self, face):
        im = Image.fromarray(face[:, :, ::-1])
        w, h = im.size
        if max(w, h) > 3 * min(w, h):
            return {}
        scale = 224 / min(w, h)
        im = im.resize((max(224,int(w*scale)), max(224,int(h*scale))), Image.Resampling.BICUBIC)
        x, y = (im.width-224)//2, (im.height-224)//2
        rgb = np.asarray(im.crop((x,y,x+224,y+224)), dtype=np.float32) / 255
        rgb -= np.array([.48145466,.4578275,.40821073], dtype=np.float32)
        rgb /= np.array([.26862954,.26130258,.27577711], dtype=np.float32)
        embedding, = self.encoder.run(["image_embeds"], {"pixel_values":rgb.transpose(2,0,1)[None]})
        scores = self.labels @ unit(embedding)[0]
        delta = scores[len(POSITIVE):].max() - scores[:len(POSITIVE)].max()
        extra = self.extra_labels @ unit(embedding)[0]
        # Contrast theatrical paint with portraits and physical mouth coverings.
        paint = extra[:len(PAINT)].max() - max(scores[:len(POSITIVE)].max(), extra[len(PAINT):].max())
        similarities = self.categories @ unit(embedding)[0]
        groups = {"human": scores[:len(POSITIVE)].max()}
        start = 0
        for name, prompts in self.groups.items():
            groups[name] = similarities[start:start+len(prompts)].max()
            start += len(prompts)
        cover = {}
        if "visible" in groups:
            baseline = max(groups.pop("visible"), groups["human"], groups["ANIMAL_DETECTED"],
                           groups["CARTOON_DETECTED"], groups["FACE_PAINT_DETECTED"])
            cover = cover_scores({k: groups.pop(k) for k in OCCLUSIONS}, baseline)
        edits = {}
        if "composite" in groups:
            edit = {name: groups.pop(name) for name in EDIT_GROUPS}
            edits = edit_scores(edit, max(groups.values()))
        return {**cover, **edits, "portrait": float(.5 + delta/4), "paint": float(.5 + paint/4),
                "subtype": subtype(groups)}

