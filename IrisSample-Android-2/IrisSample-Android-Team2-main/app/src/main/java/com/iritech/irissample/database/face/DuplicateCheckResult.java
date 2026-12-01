package com.iritech.irissample.database.face;

public class DuplicateCheckResult {
    private final boolean isDuplicate;
    private final String matchedEntityId;
    private final String matchedName;
    private final double similarity;

    public DuplicateCheckResult(boolean isDuplicate, String matchedEntityId, String matchedName, double similarity) {
        this.isDuplicate = isDuplicate;
        this.matchedEntityId = matchedEntityId;
        this.matchedName = matchedName;
        this.similarity = similarity;
    }

    public static DuplicateCheckResult noDuplicate() {
        return new DuplicateCheckResult(false, null, null, 0.0);
    }

    public static DuplicateCheckResult duplicate(String entityId, String name, double similarity) {
        return new DuplicateCheckResult(true, entityId, name, similarity);
    }

    public boolean isDuplicate() {
        return isDuplicate;
    }

    public String getMatchedEntityId() {
        return matchedEntityId;
    }

    public String getMatchedName() {
        return matchedName;
    }

    public double getSimilarity() {
        return similarity;
    }
}
