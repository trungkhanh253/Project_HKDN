package com.iritech.irissample;

/** Normalizes a student name only, after its input field has been identified. */
public final class StudentNameNormalizer {
    private StudentNameNormalizer() { }

    public static String normalize(String fullName) {
        if (fullName == null) return "";
        StringBuilder result = new StringBuilder(fullName.length());
        boolean pendingSpace = false;
        for (int offset = 0; offset < fullName.length();) {
            int codePoint = fullName.codePointAt(offset);
            offset += Character.charCount(codePoint);
            if (codePoint == ',' || codePoint == ';'
                    || Character.isWhitespace(codePoint) || Character.isSpaceChar(codePoint)) {
                pendingSpace = result.length() > 0;
            } else {
                if (pendingSpace) result.append(' ');
                result.appendCodePoint(codePoint);
                pendingSpace = false;
            }
        }
        return result.toString();
    }
}
