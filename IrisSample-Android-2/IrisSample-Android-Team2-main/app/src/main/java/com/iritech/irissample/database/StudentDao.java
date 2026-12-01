package com.iritech.irissample.database;

import androidx.room.Dao;
import androidx.room.Insert;
import androidx.room.Query;
import androidx.room.Update;
import com.iritech.irissample.database.face.FaceEmbeddingEntity;
import java.util.List;

@Dao
public interface StudentDao {
    // Never REPLACE a student: deleting/reinserting a parent can break enrollment/history.
    @Insert void insert(StudentEntity student);
    @Update int update(StudentEntity student);
    @Query("SELECT * FROM students WHERE student_id = :id LIMIT 1")
    StudentEntity getById(String id);
    @Query("SELECT * FROM students ORDER BY student_id") List<StudentEntity> getAll();
    @Query("UPDATE students SET embedding = :embedding WHERE student_id = :id")
    int updateEmbedding(String id, byte[] embedding);
    @Query("DELETE FROM students WHERE student_id = :id") int deleteById(String id);
    @Query("SELECT student_id AS entity_id, 'students' AS user_type, full_name, photo_path, "
            + "embedding AS embedding_blob, 0 AS updated_at FROM students WHERE embedding IS NOT NULL "
            + "ORDER BY student_id")
    List<FaceEmbeddingEntity> getFaceEmbeddings();
}
