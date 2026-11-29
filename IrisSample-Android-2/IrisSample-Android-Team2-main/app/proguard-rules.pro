# ==============================================================================
# ProGuard / R8 Rules - IrisSample Android Team 2
# ==============================================================================

# ------------------------------------------------------------------------------
# 1. General & Attributes
# ------------------------------------------------------------------------------
-keepattributes *Annotation*,Signature,InnerClasses,EnclosingMethod
-keepattributes SourceFile,LineNumberTable

# ------------------------------------------------------------------------------
# 2. Gson & Model Serialization
# ------------------------------------------------------------------------------
# Keep Gson annotations and serialized fields
-keepclassmembers class * {
    @com.google.gson.annotations.SerializedName <fields>;
    @com.google.gson.annotations.Expose <fields>;
}

# Keep all Sync & Auth DTO models used in API JSON serialization
-keep class com.iritech.irissample.sync.model.** { *; }
-keep class com.iritech.irissample.auth.** { *; }
-keep class com.iritech.irissample.model.** { *; }
-keep class com.iritech.irissample.database.** { *; }
-keep class com.google.gson.** { *; }

# ------------------------------------------------------------------------------
# 3. Retrofit 2 & OkHttp 3
# ------------------------------------------------------------------------------
-dontwarn retrofit2.**
-keep class retrofit2.** { *; }
-keepclasseswithmembers class * {
    @retrofit2.http.* <methods>;
}
-keep interface com.iritech.irissample.sync.api.SyncApiService { *; }
-keep interface com.iritech.irissample.auth.AuthApi { *; }
-dontwarn okhttp3.**
-dontwarn okio.**
-keep class okhttp3.** { *; }

# ------------------------------------------------------------------------------
# 4. Room Database
# ------------------------------------------------------------------------------
-keep class * extends androidx.room.RoomDatabase
-keep @androidx.room.Entity class * { *; }
-keep @androidx.room.Dao class * { *; }
-keep class com.iritech.irissample.database.face.** { *; }
-dontwarn androidx.room.paging.**

# ------------------------------------------------------------------------------
# 5. JNI & Native Methods (Iris SDK)
# ------------------------------------------------------------------------------
-keepclasseswithmembernames class * {
    native <methods>;
}
-keep class com.iritech.** { *; }
-keep class com.id2mp.** { *; }

# ------------------------------------------------------------------------------
# 6. TensorFlow Lite & Google ML Kit
# ------------------------------------------------------------------------------
-keep class org.tensorflow.lite.** { *; }
-keep class com.google.mlkit.** { *; }
-keep class com.google.android.gms.tasks.** { *; }

# ------------------------------------------------------------------------------
# 6.1 MPAndroidChart
# ------------------------------------------------------------------------------
-keep class com.github.mikephil.charting.** { *; }
-dontwarn com.github.mikephil.charting.**

# ------------------------------------------------------------------------------
# 7. AndroidX WorkManager
# ------------------------------------------------------------------------------
-keep class androidx.work.** { *; }
-keep class com.iritech.irissample.sync.worker.SyncWorker { *; }

# ------------------------------------------------------------------------------
# 8. JavaMail / Brevo SMTP
# ------------------------------------------------------------------------------
-dontwarn java.awt.**
-dontwarn javax.activation.**
-dontwarn javax.mail.**
-keep class javax.mail.** { *; }
-keep class javax.activation.** { *; }
