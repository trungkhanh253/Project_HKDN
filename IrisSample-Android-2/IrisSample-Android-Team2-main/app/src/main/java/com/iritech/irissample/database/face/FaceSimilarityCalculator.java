package com.iritech.irissample.database.face;

/**
 * Lớp tính toán độ tương đồng Cosine Similarity giữa 2 vector đặc trưng khuôn mặt.
 * Được tách biệt rõ ràng để dễ dàng viết Unit Test độc lập và đảm bảo an toàn số học.
 */
public class FaceSimilarityCalculator {

    public static final int VECTOR_DIMENSION = 192;
    // Initial compatibility threshold; CV03 must calibrate it using real capture data.
    public static final double SIMILARITY_THRESHOLD = 0.75;

    /**
     * Kiểm tra tính hợp lệ của vector embedding:
     * - Không được null
     * - Phải có đúng 192 phần tử
     * - Không chứa NaN hoặc Infinity
     * - Vector không được là zero vector hoàn toàn
     */
    public static boolean isValidEmbedding(float[] embedding) {
        if (embedding == null || embedding.length != VECTOR_DIMENSION) {
            return false;
        }

        boolean hasNonZero = false;
        for (float v : embedding) {
            if (Float.isNaN(v) || Float.isInfinite(v)) {
                return false;
            }
            if (v != 0.0f) {
                hasNonZero = true;
            }
        }
        return hasNonZero;
    }

    /**
     * Tính Cosine Similarity giữa hai vector:
     * similarity = (A . B) / (||A|| * ||B||)
     * Trả về giá trị trong khoảng [-1.0, 1.0].
     * Nếu có lỗi số học (vector 0, NaN), trả về 0.0.
     */
    public static double calculateCosineSimilarity(float[] emb1, float[] emb2) {
        if (!isValidEmbedding(emb1) || !isValidEmbedding(emb2)) {
            return 0.0;
        }

        double dotProduct = 0.0;
        double normA = 0.0;
        double normB = 0.0;

        for (int i = 0; i < VECTOR_DIMENSION; i++) {
            dotProduct += (double) emb1[i] * (double) emb2[i];
            normA += (double) emb1[i] * emb1[i];
            normB += (double) emb2[i] * emb2[i];
        }

        if (normA <= 0.0 || normB <= 0.0) {
            return 0.0;
        }

        double denom = Math.sqrt(normA) * Math.sqrt(normB);
        if (denom == 0.0 || Double.isNaN(denom) || Double.isInfinite(denom)) {
            return 0.0;
        }

        double similarity = dotProduct / denom;
        if (Double.isNaN(similarity) || Double.isInfinite(similarity)) {
            return 0.0;
        }

        // Kẹp giá trị trong khoảng [-1.0, 1.0] để tránh sai số dấu phẩy động
        if (similarity > 1.0) similarity = 1.0;
        if (similarity < -1.0) similarity = -1.0;

        return similarity;
    }

    /**
     * So khớp hai khuôn mặt dựa trên ngưỡng SIMILARITY_THRESHOLD (0.75).
     */
    public static boolean isMatch(float[] emb1, float[] emb2) {
        return calculateCosineSimilarity(emb1, emb2) >= SIMILARITY_THRESHOLD;
    }

    /**
     * So khớp với ngưỡng tùy chọn (phải nằm trong khoảng (0.0, 1.0)).
     */
    public static boolean isMatch(float[] emb1, float[] emb2, double threshold) {
        if (Double.isNaN(threshold) || threshold <= 0.0 || threshold > 1.0) {
            throw new IllegalArgumentException("Similarity threshold must be in (0, 1]");
        }
        return calculateCosineSimilarity(emb1, emb2) >= threshold;
    }
}
