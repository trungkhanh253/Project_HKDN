package com.iritech.irissample.database;

import androidx.annotation.NonNull;
import androidx.room.ColumnInfo;
import androidx.room.Entity;
import androidx.room.Index;
import androidx.room.PrimaryKey;

@Entity(tableName = "students", indices = @Index(value = "uuid", unique = true, name = "idx_students_uuid"))
public class StudentEntity {
    @PrimaryKey @NonNull @ColumnInfo(name = "student_id")
    public String studentId;
    @ColumnInfo(name = "full_name") public String fullName;
    public String email;
    public String phone;
    @ColumnInfo(name = "photo_path") public String photoPath;
    @ColumnInfo(name = "checkin_password") public String checkinPassword;
    @ColumnInfo(name = "embedding", typeAffinity = ColumnInfo.BLOB) public float[] embedding;
    public String uuid;
    @ColumnInfo(name = "updated_at", defaultValue = "0") public long updatedAt;

    public StudentEntity(@NonNull String studentId, String fullName, String email, String phone,
                         String photoPath, String checkinPassword, float[] embedding) {
        this.studentId = studentId;
        this.fullName = fullName;
        this.email = email;
        this.phone = phone;
        this.photoPath = photoPath;
        this.checkinPassword = checkinPassword;
        this.embedding = embedding;
    }
}
