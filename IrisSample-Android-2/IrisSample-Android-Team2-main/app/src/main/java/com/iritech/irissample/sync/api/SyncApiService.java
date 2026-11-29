package com.iritech.irissample.sync.api;

import com.google.gson.JsonObject;
import com.iritech.irissample.sync.model.SyncPullResponse;
import com.iritech.irissample.sync.model.SyncPushRequest;
import com.iritech.irissample.sync.model.SyncPushResponse;
import retrofit2.Call;
import retrofit2.http.Body;
import retrofit2.http.GET;
import retrofit2.http.POST;
import retrofit2.http.Query;

/**
 * Interface Retrofit định nghĩa các endpoints đồng bộ của Backend
 */
public interface SyncApiService {

    @POST("api/v1/sync/push")
    Call<SyncPushResponse> pushChanges(@Body SyncPushRequest request);

    @GET("api/v1/sync/pull?format=flat")
    Call<SyncPullResponse> pullChanges(
            @Query("after_seq") long afterSeq,
            @Query("limit") int limit
    );

    @GET("api/v1/sync/status")
    Call<JsonObject> getSyncStatus();

    @POST("api/v1/auth/password-reset/request")
    Call<JsonObject> requestPasswordReset(@Body JsonObject request);

    @POST("api/v1/auth/password-reset/verify")
    Call<JsonObject> verifyPasswordReset(@Body JsonObject request);

    @POST("api/v1/auth/password-reset/confirm")
    Call<JsonObject> confirmPasswordReset(@Body JsonObject request);

    @POST("api/v1/email/report")
    Call<JsonObject> sendReportEmail(@Body JsonObject request);

    @POST("api/v1/email/account-notification")
    Call<JsonObject> sendAccountNotification(@Body JsonObject request);
}
