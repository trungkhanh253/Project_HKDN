package com.iritech.irissample.sync.api;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import com.iritech.irissample.network.ApiError;
import com.iritech.irissample.sync.model.SyncPullResponse;

import org.junit.Test;

import okhttp3.MediaType;
import okhttp3.OkHttpClient;
import okhttp3.ResponseBody;
import retrofit2.Response;
import retrofit2.Retrofit;
import retrofit2.converter.gson.GsonConverterFactory;

public class SyncHttpContractTest {
    @Test
    public void pullUsesDocumentedCursorAndFlatResponse() throws Exception {
        final String[] path = new String[1];
        OkHttpClient client = new OkHttpClient.Builder().addInterceptor(chain -> {
            path[0] = chain.request().url().toString();
            return new okhttp3.Response.Builder()
                    .request(chain.request())
                    .protocol(okhttp3.Protocol.HTTP_1_1)
                    .code(200)
                    .message("OK")
                    .body(ResponseBody.create(MediaType.parse("application/json"),
                            "{\"new_seq\":7,\"has_more\":false,\"changes\":[]}"))
                    .build();
        }).build();
        SyncApiService service = new Retrofit.Builder()
                .baseUrl("http://localhost:5000/")
                .client(client)
                .addConverterFactory(GsonConverterFactory.create())
                .build().create(SyncApiService.class);

        Response<SyncPullResponse> response = service.pullChanges(5, 100).execute();

        assertTrue(response.isSuccessful());
        assertEquals(7, response.body().getNewSeq());
        assertEquals("http://localhost:5000/api/v1/sync/pull?format=flat&after_seq=5&limit=100", path[0]);
    }

    @Test
    public void parsesStructuredBackendError() {
        Response<?> response = Response.error(422, ResponseBody.create(
                MediaType.parse("application/json"),
                "{\"error\":{\"code\":\"VALIDATION_ERROR\",\"message\":\"Invalid student\"}}"));
        assertEquals("VALIDATION_ERROR: Invalid student", ApiError.message(response));
    }
}
