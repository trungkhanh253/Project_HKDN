package com.iritech.irissample;

/** Import rights for the three product roles. ADMIN is the teacher role in the database. */
final class ImportPermissions {
    private ImportPermissions() { }

    static boolean canImportTeachers(DatabaseHelper db, String email) {
        return AccessPolicy.decide(role(db, email), AccessPolicy.Action.ADMIN_MANAGE, false)
                == AccessPolicy.Decision.ALLOW;
    }

    static boolean canImportSubjects(DatabaseHelper db, String email) {
        return AccessPolicy.decide(role(db, email), AccessPolicy.Action.SUBJECT_CREATE, false)
                == AccessPolicy.Decision.ALLOW;
    }

    static boolean canImportStudents(DatabaseHelper db, String email, String subjectId) {
        AccessPolicy.Decision decision = AccessPolicy.decide(role(db, email),
                AccessPolicy.Action.STUDENT_IMPORT, false);
        if (decision == AccessPolicy.Decision.ALLOW) return true;
        if (decision != AccessPolicy.Decision.OWN_ONLY || subjectId == null || subjectId.isEmpty()) return false;
        String adminId = db.getAdminIdByEmail(email);
        return adminId != null && db.isSubjectOwnedByAdmin(subjectId, adminId);
    }

    private static String role(DatabaseHelper db, String email) {
        return db == null || email == null || email.isEmpty() ? null : db.getAdminRole(email);
    }
}
