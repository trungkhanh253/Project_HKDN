package com.iritech.irissample.database.face;

import androidx.annotation.NonNull;
import androidx.room.ColumnInfo;
import androidx.room.Entity;
import androidx.room.Index;

/**
 * Entity Room lưu trữ vector đặc trưng khuôn mặt phục vụ chống trùng khuôn mặt.
 * Chỉ lưu trữ thông tin thực sự cần thiết, không trùng lặp các dữ liệu nghiệp vụ khác.
 */
@Entity(
    tableName = "face_embeddings",
    primaryKeys = {"entity_id", "user_type"},
    indices = {@Index(value = {"user_type"})}
)
public class FaceEmbeddingEntity {

    @NonNull
    @ColumnInfo(name = "entity_id")
    private String entityId; // student_id hoặc admin_id

    @NonNull
    @ColumnInfo(name = "user_type")
    private String userType; // "students" hoặc "admins"

    @ColumnInfo(name = "full_name")
    private String fullName;

    @ColumnInfo(name = "photo_path")
    private String photoPath;

    @ColumnInfo(name = "embedding_blob", typeAffinity = ColumnInfo.BLOB)
    private byte[] embeddingBlob; // Dữ liệu 192 float đã đóng gói nhị phân (768 bytes)

    @ColumnInfo(name = "updated_at")
    private long updatedAt;

    public FaceEmbeddingEntity(@NonNull String entityId,
                               @NonNull String userType,
                               String fullName,
                               String photoPath,
                               byte[] embeddingBlob,
                               long updatedAt) {
        this.entityId = entityId;
        this.userType = userType;
        this.fullName = fullName;
        this.photoPath = photoPath;
        this.embeddingBlob = embeddingBlob;
        this.updatedAt = updatedAt;
    }

    @NonNull
    public String getEntityId() {
        return entityId;
    }

    public void setEntityId(@NonNull String entityId) {
        this.entityId = entityId;
    }

    @NonNull
    public String getUserType() {
        return userType;
    }

    public void setUserType(@NonNull String userType) {
        this.userType = userType;
    }

    public String getFullName() {
        return fullName;
    }

    public void setFullName(String fullName) {
        this.fullName = fullName;
    }

    public String getPhotoPath() {
        return photoPath;
    }

    public void setPhotoPath(String photoPath) {
        this.photoPath = photoPath;
    }

    public byte[] getEmbeddingBlob() {
        return embeddingBlob;
    }

    public void setEmbeddingBlob(byte[] embeddingBlob) {
        this.embeddingBlob = embeddingBlob;
    }

    public long getUpdatedAt() {
        return updatedAt;
    }

    public void setUpdatedAt(long updatedAt) {
        this.updatedAt = updatedAt;
    }
}
