package com.iritech.irissample;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Rect;
import android.os.Build;
import android.util.Log;

import androidx.room.Room;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;

import com.google.android.gms.tasks.Tasks;
import com.google.mlkit.vision.common.InputImage;
import com.google.mlkit.vision.face.Face;
import com.google.mlkit.vision.face.FaceDetection;
import com.google.mlkit.vision.face.FaceDetector;
import com.google.mlkit.vision.face.FaceDetectorOptions;
import com.iritech.irissample.database.StudentDao;
import com.iritech.irissample.database.StudentEntity;
import com.iritech.irissample.database.face.DuplicateCheckResult;
import com.iritech.irissample.database.face.FaceDatabase;
import com.iritech.irissample.database.face.FaceEmbeddingConverter;
import com.iritech.irissample.database.face.FaceEmbeddingEntity;
import com.iritech.irissample.database.face.FaceMatcher;
import com.iritech.irissample.database.face.FaceSimilarityCalculator;

import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;

import java.io.File;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertTrue;

@RunWith(AndroidJUnit4.class)
public class FaceBenchmarkTest {
    private static final String TAG = "AI_BENCHMARK";
    private static final int FACE_COUNT = 5;
    private static final int SESSIONS = 3;
    private static final int PIPELINE_REPEATS_PER_IMAGE = 10;
    private static final int ROOM_ITERATIONS = 1000;
    private static final int ROOM_WARMUP_ITERATIONS = 200;
    private static final String FACE_DIR = "benchmark_faces";
    private static final double NS_PER_SECOND = 1_000_000_000.0;

    private Context context;

    @Before
    public void setUp() {
        context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        Log.i(TAG, String.format(Locale.US,
                "AI_BENCHMARK,device,model=%s,android=%s,sdk=%d,abis=%s,cores=%d",
                Build.MODEL.replace(',', ' '),
                Build.VERSION.RELEASE,
                Build.VERSION.SDK_INT,
                Arrays.toString(Build.SUPPORTED_ABIS).replace(" ", "").replace("[", "").replace("]", ""),
                Runtime.getRuntime().availableProcessors()));
    }

    @Test
    public void benchmarkRealFacePipeline() throws Exception {
        List<File> files = loadFaceFiles();
        FaceDetector detector = createDetector();
        FaceMatchHelper model = new FaceMatchHelper(context);
        try {
            warmUpPipeline(detector, model, files.get(0));

            double[] detectMeans = new double[SESSIONS];
            double[] cropMeans = new double[SESSIONS];
            double[] extractMeans = new double[SESSIONS];
            double[] totalMeans = new double[SESSIONS];

            for (int session = 0; session < SESSIONS; session++) {
                int samples = files.size() * PIPELINE_REPEATS_PER_IMAGE;
                long[] detectNs = new long[samples];
                long[] cropNs = new long[samples];
                long[] extractNs = new long[samples];
                long[] totalNs = new long[samples];
                int sample = 0;

                for (int repeat = 0; repeat < PIPELINE_REPEATS_PER_IMAGE; repeat++) {
                    for (File file : files) {
                        Bitmap bitmap = decodeFace(file);
                        try {
                            long startNs = System.nanoTime();
                            List<Face> faces = Tasks.await(detector.process(InputImage.fromBitmap(bitmap, 0)));
                            long detectedNs = System.nanoTime();
                            Bitmap crop = cropFace(bitmap, faces, file.getName());
                            long croppedNs = System.nanoTime();
                            try {
                                float[] vector = model.getFaceEmbedding(crop);
                                long extractedNs = System.nanoTime();
                                assertNotNull(vector);
                                assertTrue(FaceSimilarityCalculator.isValidEmbedding(vector));

                                detectNs[sample] = detectedNs - startNs;
                                cropNs[sample] = croppedNs - detectedNs;
                                extractNs[sample] = extractedNs - croppedNs;
                                totalNs[sample] = extractedNs - startNs;
                                sample++;
                            } finally {
                                crop.recycle();
                            }
                        } finally {
                            bitmap.recycle();
                        }
                    }
                }

                detectMeans[session] = meanSeconds(detectNs);
                cropMeans[session] = meanSeconds(cropNs);
                extractMeans[session] = meanSeconds(extractNs);
                totalMeans[session] = meanSeconds(totalNs);

                Log.i(TAG, String.format(Locale.US,
                        "AI_BENCHMARK,real_pipeline,session=%d,images=%d,samples=%d,detect_s=%.6f,crop_s=%.6f,extract_s=%.6f,total_s=%.6f",
                        session + 1,
                        files.size(),
                        samples,
                        detectMeans[session],
                        cropMeans[session],
                        extractMeans[session],
                        totalMeans[session]));
            }

            Log.i(TAG, String.format(Locale.US,
                    "AI_BENCHMARK,real_pipeline_summary,images=%d,detect_s=%.6f,crop_s=%.6f,extract_s=%.6f,total_s=%.6f",
                    files.size(),
                    median(detectMeans),
                    median(cropMeans),
                    median(extractMeans),
                    median(totalMeans)));
        } finally {
            detector.close();
            model.close();
        }
    }

    @Test
    public void benchmarkRealFaceRoomCompare() throws Exception {
        List<File> files = loadFaceFiles();
        FaceDetector detector = createDetector();
        FaceMatchHelper model = new FaceMatchHelper(context);
        FaceDatabase db = Room.inMemoryDatabaseBuilder(context, FaceDatabase.class)
                .allowMainThreadQueries()
                .build();
        try {
            List<float[]> vectors = extractVectors(detector, model, files);
            StudentDao studentDao = db.studentDao();
            for (int i = 0; i < FACE_COUNT; i++) {
                studentDao.insert(new StudentEntity(
                        studentId(i),
                        "Sinh viên " + (i + 1),
                        null,
                        null,
                        null,
                        null,
                        vectors.get(i).clone()));
            }

            String firstId = studentId(0);
            String secondId = studentId(1);
            byte[] saveBlob = FaceEmbeddingConverter.fromFloatArray(vectors.get(0));
            assertNotNull(saveBlob);

            for (int i = 0; i < ROOM_WARMUP_ITERATIONS; i++) {
                studentDao.updateEmbedding(firstId, saveBlob);
                StudentEntity first = studentDao.getById(firstId);
                StudentEntity second = studentDao.getById(secondId);
                assertNotNull(first);
                assertNotNull(second);
                model.compareFaces(first.embedding, second.embedding);
                List<FaceEmbeddingEntity> candidates = studentDao.getFaceEmbeddings();
                DuplicateCheckResult result = FaceMatcher.findBestMatch(
                        vectors.get(0), candidates, "students", null);
                assertTrue(result.isDuplicate());
            }

            boolean expectedMatch = FaceSimilarityCalculator.isMatch(vectors.get(0), vectors.get(1));
            double[] saveMeans = new double[SESSIONS];
            double[] loadMeans = new double[SESSIONS];
            double[] compareMeans = new double[SESSIONS];
            double[] searchMeans = new double[SESSIONS];

            for (int session = 0; session < SESSIONS; session++) {
                long[] saveNs = new long[ROOM_ITERATIONS];
                for (int i = 0; i < ROOM_ITERATIONS; i++) {
                    long startNs = System.nanoTime();
                    studentDao.updateEmbedding(firstId, saveBlob);
                    saveNs[i] = System.nanoTime() - startNs;
                }

                long[] loadNs = new long[ROOM_ITERATIONS];
                long[] compareNs = new long[ROOM_ITERATIONS];
                boolean observedMatch = false;
                for (int i = 0; i < ROOM_ITERATIONS; i++) {
                    long startNs = System.nanoTime();
                    StudentEntity first = studentDao.getById(firstId);
                    long firstLoadedNs = System.nanoTime();
                    StudentEntity second = studentDao.getById(secondId);
                    long secondLoadedNs = System.nanoTime();
                    observedMatch = model.compareFaces(first.embedding, second.embedding);
                    long comparedNs = System.nanoTime();

                    loadNs[i] = (firstLoadedNs - startNs) + (secondLoadedNs - firstLoadedNs);
                    compareNs[i] = comparedNs - secondLoadedNs;
                }
                assertEquals(expectedMatch, observedMatch);

                long[] searchNs = new long[ROOM_ITERATIONS];
                boolean observedSearchMatch = false;
                for (int i = 0; i < ROOM_ITERATIONS; i++) {
                    long startNs = System.nanoTime();
                    List<FaceEmbeddingEntity> candidates = studentDao.getFaceEmbeddings();
                    DuplicateCheckResult result = FaceMatcher.findBestMatch(
                            vectors.get(0), candidates, "students", null);
                    searchNs[i] = System.nanoTime() - startNs;
                    observedSearchMatch = result.isDuplicate();
                }
                assertTrue(observedSearchMatch);

                saveMeans[session] = meanSeconds(saveNs);
                loadMeans[session] = meanSeconds(loadNs) / 2.0;
                compareMeans[session] = meanSeconds(compareNs);
                searchMeans[session] = meanSeconds(searchNs);

                Log.i(TAG, String.format(Locale.US,
                        "AI_BENCHMARK,real_room,session=%d,images=%d,iterations=%d,save_s=%.6f,load_s=%.6f,compare_s=%.6f,search5_s=%.6f,search5_per_person_s=%.6f,match=%s,search_match=%s",
                        session + 1,
                        FACE_COUNT,
                        ROOM_ITERATIONS,
                        saveMeans[session],
                        loadMeans[session],
                        compareMeans[session],
                        searchMeans[session],
                        searchMeans[session] / FACE_COUNT,
                        expectedMatch,
                        observedSearchMatch));
            }

            Log.i(TAG, String.format(Locale.US,
                    "AI_BENCHMARK,real_room_summary,images=%d,iterations=%d,save_s=%.6f,load_s=%.6f,compare_s=%.6f,search5_s=%.6f,search5_per_person_s=%.6f,match=%s",
                    FACE_COUNT,
                    ROOM_ITERATIONS,
                    median(saveMeans),
                    median(loadMeans),
                    median(compareMeans),
                    median(searchMeans),
                    median(searchMeans) / FACE_COUNT,
                    expectedMatch));
        } finally {
            db.close();
            detector.close();
            model.close();
        }
    }

    @Test
    public void verifyVectorContract() throws Exception {
        List<File> files = loadFaceFiles();
        FaceDetector detector = createDetector();
        FaceMatchHelper model = new FaceMatchHelper(context);
        Bitmap bitmap = decodeFace(files.get(0));
        try {
            Bitmap crop = detectAndCrop(detector, bitmap, files.get(0).getName());
            try {
                float[] vector = model.getFaceEmbedding(crop);
                assertNotNull(vector);
                assertEquals(FaceSimilarityCalculator.VECTOR_DIMENSION, vector.length);
                assertTrue(FaceSimilarityCalculator.isValidEmbedding(vector));
                Log.i(TAG, String.format(Locale.US,
                        "AI_BENCHMARK,contract,vector_length=%d,valid=true", vector.length));
            } finally {
                crop.recycle();
            }
        } finally {
            bitmap.recycle();
            detector.close();
            model.close();
        }
    }

    private List<float[]> extractVectors(FaceDetector detector, FaceMatchHelper model,
                                         List<File> files) throws Exception {
        List<float[]> vectors = new ArrayList<>(FACE_COUNT);
        for (File file : files) {
            Bitmap bitmap = decodeFace(file);
            try {
                Bitmap crop = detectAndCrop(detector, bitmap, file.getName());
                try {
                    float[] vector = model.getFaceEmbedding(crop);
                    assertNotNull(vector);
                    assertTrue(FaceSimilarityCalculator.isValidEmbedding(vector));
                    vectors.add(vector);
                } finally {
                    crop.recycle();
                }
            } finally {
                bitmap.recycle();
            }
        }
        assertEquals(FACE_COUNT, vectors.size());
        return vectors;
    }

    private void warmUpPipeline(FaceDetector detector, FaceMatchHelper model, File file) throws Exception {
        Bitmap bitmap = decodeFace(file);
        try {
            Bitmap crop = detectAndCrop(detector, bitmap, file.getName());
            try {
                assertNotNull(model.getFaceEmbedding(crop));
            } finally {
                crop.recycle();
            }
        } finally {
            bitmap.recycle();
        }
    }

    private List<File> loadFaceFiles() {
        File dir = context.getExternalFilesDir(FACE_DIR);
        if (dir == null || !dir.isDirectory()) {
            throw new AssertionError("Không tìm thấy thư mục ảnh: " + FACE_DIR);
        }
        File[] files = dir.listFiles((directory, name) -> {
            String lower = name.toLowerCase(Locale.US);
            return lower.endsWith(".jpg") || lower.endsWith(".jpeg") || lower.endsWith(".png");
        });
        assertNotNull(files);
        Arrays.sort(files);
        assertTrue("Cần ít nhất " + FACE_COUNT + " ảnh, hiện có " + files.length, files.length >= FACE_COUNT);
        return new ArrayList<>(Arrays.asList(files).subList(0, FACE_COUNT));
    }

    private Bitmap decodeFace(File file) {
        Bitmap bitmap = BitmapFactory.decodeFile(file.getAbsolutePath());
        assertNotNull("Không đọc được ảnh: " + file.getName(), bitmap);
        return bitmap;
    }

    private Bitmap detectAndCrop(FaceDetector detector, Bitmap bitmap, String source) throws Exception {
        List<Face> faces = Tasks.await(detector.process(InputImage.fromBitmap(bitmap, 0)));
        return cropFace(bitmap, faces, source);
    }

    private Bitmap cropFace(Bitmap bitmap, List<Face> faces, String source) {
        Log.i(TAG, String.format(Locale.US,
                "AI_BENCHMARK,detect,source=%s,width=%d,height=%d,faces=%d",
                source, bitmap.getWidth(), bitmap.getHeight(), faces.size()));
        assertEquals("Expected exactly one face in " + source + " but found " + faces.size(),
                1, faces.size());
        Rect bounds = new Rect(faces.get(0).getBoundingBox());
        if (!bounds.intersect(0, 0, bitmap.getWidth(), bitmap.getHeight())) {
            throw new AssertionError("Vùng khuôn mặt nằm ngoài ảnh");
        }
        return Bitmap.createBitmap(bitmap, bounds.left, bounds.top, bounds.width(), bounds.height());
    }

    private FaceDetector createDetector() {
        return FaceDetection.getClient(new FaceDetectorOptions.Builder()
                .setPerformanceMode(FaceDetectorOptions.PERFORMANCE_MODE_FAST)
                .setMinFaceSize(0.15f)
                .build());
    }

    private static String studentId(int index) {
        return String.format(Locale.US, "SV%03d", index);
    }

    private static double meanSeconds(long[] values) {
        double total = 0.0;
        for (long value : values) {
            total += value;
        }
        return total / values.length / NS_PER_SECOND;
    }

    private static double median(double[] values) {
        double[] sorted = values.clone();
        Arrays.sort(sorted);
        int middle = sorted.length / 2;
        return sorted.length % 2 == 0
                ? (sorted[middle - 1] + sorted[middle]) / 2.0
                : sorted[middle];
    }
}
