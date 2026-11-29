package com.iritech.irissample.auth;

import okhttp3.*;
import org.junit.*;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;
import java.util.concurrent.atomic.AtomicInteger;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk=29)
public class TokenAuthenticatorRobolectricTest {
    private final AuthTokenStore tokens = new AuthTokenStore.Memory();
    private final AtomicInteger calls = new AtomicInteger();
    private int status=200;
    private String body="{\"access_token\":\"renewed-access\",\"refresh_token\":\"renewed-refresh\"}";
    private boolean timeout;
    private TokenAuthenticator authenticator;
    @Before public void setup() {
        tokens.setAuthToken("expired-access"); tokens.setRefreshToken("test-refresh");
        OkHttpClient refresh=new OkHttpClient.Builder().addInterceptor(chain -> {
            calls.incrementAndGet();
            assertEquals("/api/v1/auth/refresh",chain.request().url().encodedPath());
            assertEquals("POST",chain.request().method());
            okio.Buffer content=new okio.Buffer(); chain.request().body().writeTo(content);
            assertTrue(content.readUtf8().contains("test-refresh"));
            if(timeout) throw new java.net.SocketTimeoutException("test-only-sensitive-marker");
            return new Response.Builder().request(chain.request()).protocol(Protocol.HTTP_1_1)
                .code(status).message("test").body(ResponseBody.create(MediaType.parse("application/json"),body)).build();
        }).build();
        authenticator=new TokenAuthenticator(tokens,"http://127.0.0.1:5000/",refresh);
    }
    private Response unauthorized(String path) {
        return new Response.Builder().request(new Request.Builder().url("http://127.0.0.1:5000/api/v1/auth/"+path)
                .header("Authorization","Bearer expired-access").build())
                .protocol(Protocol.HTTP_1_1).code(401).message("test").build();
    }
    @Test public void expiredAccessRefreshesAndRetriesWithNewToken() throws Exception {
        Request retry=authenticator.authenticate(null,unauthorized("me"));
        assertNotNull(retry); assertEquals("Bearer renewed-access",retry.header("Authorization"));
        assertEquals("renewed-refresh",tokens.getRefreshToken()); assertEquals(1,calls.get());
    }
    @Test public void second401DoesNotRefreshAgain() throws Exception {
        Response prior=unauthorized("me");
        Response second=prior.newBuilder().priorResponse(prior).build();
        assertNull(authenticator.authenticate(null,second)); assertEquals(0,calls.get());
    }
    @Test public void wrongLoginNeverRefreshes() throws Exception {
        assertNull(authenticator.authenticate(null,unauthorized("login"))); assertEquals(0,calls.get());
    }
    @Test public void refresh401ClearsOnlyAttemptTokens() throws Exception {
        com.iritech.irissample.sync.data.AndroidSyncPrefs prefs=new com.iritech.irissample.sync.data.AndroidSyncPrefs(org.robolectric.RuntimeEnvironment.getApplication());
        prefs.setAuthToken("persisted-old-access"); prefs.setRefreshToken("persisted-old-refresh");
        status=401;
        assertNull(authenticator.authenticate(null,unauthorized("me")));
        assertNull(tokens.getAuthToken()); assertNull(tokens.getRefreshToken());
        assertEquals("persisted-old-access",prefs.getAuthToken()); assertEquals("persisted-old-refresh",prefs.getRefreshToken());
    }
    @Test public void missingRefreshTokenCannotRetry() throws Exception {
        tokens.setRefreshToken(null); assertNull(authenticator.authenticate(null,unauthorized("me"))); assertEquals(0,calls.get());
    }
    @Test public void invalidRefreshJsonIsRejected() throws Exception {
        body="{broken"; assertNull(authenticator.authenticate(null,unauthorized("me"))); assertEquals("expired-access",tokens.getAuthToken());
    }
    @Test public void missingAccessTokenIsRejected() throws Exception {
        body="{}"; assertNull(authenticator.authenticate(null,unauthorized("me"))); assertEquals("expired-access",tokens.getAuthToken());
    }
    @Test public void timeoutDoesNotChangeTokens() throws Exception {
        timeout=true;
        try { authenticator.authenticate(null,unauthorized("me")); fail("Expected IOException"); }
        catch(java.io.IOException expected) { assertEquals("expired-access",tokens.getAuthToken()); }
    }
    @Test public void concurrentRefreshReusesAlreadyRotatedToken() throws Exception {
        tokens.setAuthToken("already-renewed");
        Request retry=authenticator.authenticate(null,unauthorized("me"));
        assertEquals("Bearer already-renewed",retry.header("Authorization")); assertEquals(0,calls.get());
    }
}
