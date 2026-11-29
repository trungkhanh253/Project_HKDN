package com.iritech.irissample.database;

/** Shared by the legacy bootstrap and Room. Other attendance tables stay intact. */
public final class StudentSchema {
    private StudentSchema() { }

    public static final int VERSION = 24;
    public static final String CREATE_STUDENTS = "CREATE TABLE IF NOT EXISTS students ("
            + "student_id TEXT NOT NULL PRIMARY KEY, full_name TEXT, email TEXT, phone TEXT, "
            + "photo_path TEXT, checkin_password TEXT, embedding BLOB, uuid TEXT, "
            + "updated_at INTEGER NOT NULL DEFAULT 0)";
    public static final String CREATE_FACES = "CREATE TABLE IF NOT EXISTS face_embeddings ("
            + "entity_id TEXT NOT NULL, user_type TEXT NOT NULL, full_name TEXT, photo_path TEXT, "
            + "embedding_blob BLOB, updated_at INTEGER NOT NULL, PRIMARY KEY(entity_id, user_type))";
    public static final String CREATE_FACE_INDEX = "CREATE INDEX IF NOT EXISTS "
            + "index_face_embeddings_user_type ON face_embeddings(user_type)";

    // SQLiteOpenHelper runs these inside its upgrade transaction, before enabling foreign keys.
    // Rebuilding also fixes SQLite's nullable TEXT PRIMARY KEY to match Room's non-null key.
    public static final String[] MIGRATE_20_21 = {
            CREATE_STUDENTS.replace("students (", "students_cv1_new ("),
            "INSERT INTO students_cv1_new (student_id,full_name,email,phone,photo_path,checkin_password) "
                    + "SELECT student_id,full_name,email,phone,photo_path,checkin_password FROM students",
            "DROP TABLE students",
            "ALTER TABLE students_cv1_new RENAME TO students",
            CREATE_FACES, CREATE_FACE_INDEX
    };
}
