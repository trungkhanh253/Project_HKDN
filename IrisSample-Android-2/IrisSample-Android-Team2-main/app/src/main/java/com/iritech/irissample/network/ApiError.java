package com.iritech.irissample.network;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import retrofit2.Response;

/** Reads the backend's {"error":{"code","message"}} response. */
public final class ApiError {
    private ApiError() {}

    public static String message(Response<?> response) {
        try {
            if (response.errorBody() != null) {
                JsonObject body = new JsonParser().parse(response.errorBody().string()).getAsJsonObject();
                JsonObject error = body.getAsJsonObject("error");
                if (error != null && error.has("message")) {
                    String message = error.get("message").getAsString();
                    String code = error.has("code") ? error.get("code").getAsString() : "HTTP " + response.code();
                    return code + ": " + message;
                }
            }
        } catch (Exception ignored) {
            // An invalid error body must not hide the HTTP status.
        }
        return "HTTP " + response.code();
    }
}
