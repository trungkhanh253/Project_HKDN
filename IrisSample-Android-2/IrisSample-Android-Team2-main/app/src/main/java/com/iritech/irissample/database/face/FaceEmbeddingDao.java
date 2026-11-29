package com.iritech.irissample.database.face;

import androidx.room.Dao;
import androidx.room.Insert;
import androidx.room.OnConflictStrategy;
import androidx.room.Query;
import androidx.room.Transaction;
import java.util.List;

@Dao
public interface FaceEmbeddingDao {

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    void insertOrUpdate(FaceEmbeddingEntity entity);

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    void insertAll(List<FaceEmbeddingEntity> entities);

    @Query("SELECT * FROM face_embeddings WHERE user_type = :userType ORDER BY updated_at DESC")
    List<FaceEmbeddingEntity> getByUserType(String userType);

    @Query("SELECT * FROM face_embeddings ORDER BY updated_at DESC")
    List<FaceEmbeddingEntity> getAll();

    @Query("SELECT * FROM face_embeddings WHERE entity_id = :entityId AND user_type = :userType LIMIT 1")
    FaceEmbeddingEntity getByEntityId(String entityId, String userType);

    @Query("DELETE FROM face_embeddings WHERE entity_id = :entityId AND user_type = :userType")
    int deleteByEntityId(String entityId, String userType);

    @Query("SELECT COUNT(*) FROM face_embeddings")
    int getCount();

    @Query("DELETE FROM face_embeddings")
    void clearAll();
}
