package com.iritech.irissample;

import android.content.Intent;
import android.database.Cursor;
import android.widget.EditText;
import android.widget.TextView;
import com.iritech.irissample.auth.*;
import com.iritech.irissample.sync.data.AndroidSyncPrefs;
import com.iritech.irissample.sync.data.SQLiteSyncRepository;
import okhttp3.*;
import org.junit.*;
import org.junit.runner.RunWith;
import org.robolectric.*;
import org.robolectric.annotation.Config;
import retrofit2.Retrofit;
import retrofit2.converter.gson.GsonConverterFactory;
import java.util.concurrent.atomic.AtomicInteger;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk=29)
public class ServerLoginRobolectricTest {
    static AuthRepository repository;
    private org.robolectric.android.controller.ActivityController<TestLoginActivity> controller;
    private AndroidSyncPrefs prefs;
    private DatabaseHelper db;
    private String role = "ADMIN";
    private String meId = "REMOTE";
    private int loginCode = 200, meCode = 200;
    private boolean timeout, malformed;
    private String enteredPassword = SECRET, serverPassword = SECRET;
    private String loginBody, meAuthorization;
    private java.util.concurrent.CountDownLatch meEntered, releaseMe;
    private final AtomicInteger requests = new AtomicInteger();
    private static final String EMAIL="tv5-server@example.invalid";
    private static final String SECRET="test-only-server-password";
    private static final String LEAK="test-only-sensitive-marker";

    public static class TestLoginActivity extends LoginActivity {
        @Override protected void scheduleServerSync() { }
        @Override protected AuthRepository createAuthRepository() { return repository; }
    }

    @Before public void setup() {
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
        RuntimeEnvironment.getApplication().getSharedPreferences("attendance_sync_preferences",0).edit().clear().commit();
        AccessPolicy.clearSession(RuntimeEnvironment.getApplication());
        prefs=new AndroidSyncPrefs(RuntimeEnvironment.getApplication());
        prefs.setServerMode(true);
        prefs.setServerUrl("http://127.0.0.1:5000/");
        prefs.setAuthToken("old-access"); prefs.setRefreshToken("old-refresh");
        db=DatabaseHelper.getInstance(RuntimeEnvironment.getApplication());
        OkHttpClient client=new OkHttpClient.Builder().addInterceptor(chain -> {
            requests.incrementAndGet();
            if(timeout) throw new java.net.SocketTimeoutException(LEAK);
            boolean login=chain.request().url().encodedPath().endsWith("/login");
            if (login) {
                okio.Buffer buffer = new okio.Buffer(); chain.request().body().writeTo(buffer);
                loginBody = buffer.readUtf8();
            } else {
                meAuthorization = chain.request().header("Authorization");
                if (meEntered != null) {
                    meEntered.countDown();
                    try { releaseMe.await(5, java.util.concurrent.TimeUnit.SECONDS); }
                    catch (InterruptedException interrupted) { Thread.currentThread().interrupt(); throw new java.io.IOException(); }
                }
            }
            int status=login?loginCode:meCode;
            if (login && !new com.google.gson.JsonParser().parse(loginBody).getAsJsonObject().get("password").getAsString().equals(serverPassword)) status=401;
            String id=login?"REMOTE":meId;
            String admin="{\"admin_id\":\""+id+"\",\"email\":\""+EMAIL+"\",\"full_name\":\"TV5\",\"role\":\""+role+"\",\"uuid\":\"remote-uuid\"}";
            String body=status==200?(login?"{\"access_token\":\"new-access\",\"refresh_token\":\"new-refresh\",\"admin\":"+admin+"}":"{\"admin\":"+admin+"}"):
                "{\"error\":{\"code\":\"INVALID_TOKEN\",\"message\":\""+LEAK+"\"}}";
            return new Response.Builder().request(chain.request()).protocol(Protocol.HTTP_1_1)
                .code(status).message("test").body(ResponseBody.create(MediaType.parse("application/json"),malformed?"{broken":body)).build();
        }).build();
        AuthApi api=new Retrofit.Builder().baseUrl("http://127.0.0.1:5000/")
            .client(client).callbackExecutor(command -> new android.os.Handler(android.os.Looper.getMainLooper()).post(command)).addConverterFactory(GsonConverterFactory.create()).build().create(AuthApi.class);
        repository=new AuthRepository(RuntimeEnvironment.getApplication(),api);
    }
    @After public void cleanup() {
        AccessPolicy.clearSession(RuntimeEnvironment.getApplication());
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
        if (releaseMe != null) releaseMe.countDown();
        repository=null;
    }
    private TestLoginActivity launch() {
        controller=Robolectric.buildActivity(TestLoginActivity.class).setup();
        TestLoginActivity activity=controller.get();
        ((EditText)activity.findViewById(R.id.editTextEmail)).setText(EMAIL);
        ((EditText)activity.findViewById(R.id.editTextPassword)).setText(enteredPassword);
        activity.findViewById(R.id.buttonLogin).performClick();
        return activity;
    }
    private TestLoginActivity login() throws Exception {
        TestLoginActivity activity=launch();
        long deadline=System.nanoTime()+java.util.concurrent.TimeUnit.SECONDS.toNanos(10);
        while(!activity.isFinishing() && !activity.findViewById(R.id.buttonLogin).isEnabled() && System.nanoTime()<deadline) {
            Shadows.shadowOf(android.os.Looper.getMainLooper()).idle(); Thread.sleep(10);
        }
        Shadows.shadowOf(android.os.Looper.getMainLooper()).idle();
        assertTrue(activity.isFinishing() || activity.findViewById(R.id.buttonLogin).isEnabled());
        return activity;
    }
    private void failed(TestLoginActivity activity) {
        assertNull(AccessPolicy.email());
        Intent intent;
        while((intent=Shadows.shadowOf(activity).getNextStartedActivity())!=null)
            assertFalse(intent.getComponent()!=null && MainActivity.class.getName().equals(intent.getComponent().getClassName()));
        assertEquals("old-access",prefs.getAuthToken());
        assertEquals("old-refresh",prefs.getRefreshToken());
        assertFalse(((TextView)activity.findViewById(R.id.textViewError)).getText().toString().contains(LEAK));
    }
    @Test public void meFailurePreservesTokensAndData() throws Exception {
        db.setLastSeq(12); prefs.setServerAccountId("REMOTE"); meCode=500;
        db.applyRemote(() -> db.getWritableDatabase().execSQL("INSERT INTO students(student_id,full_name) VALUES('KEEP','Keep')"));
        failed(login());
        try(Cursor c=db.getReadableDatabase().rawQuery("SELECT COUNT(*) FROM students WHERE student_id='KEEP'",null)) {
            assertTrue(c.moveToFirst()); assertEquals(1,c.getInt(0));
        }
        assertEquals(12,db.getLastSeq());
    }
    @Test public void wrongPasswordDoesNotCreateAccountOrLeakError() throws Exception {
        loginCode=401; failed(login()); assertNull(db.getAdminIdByEmail(EMAIL));
    }
    @Test public void networkFailureDoesNotLeakException() throws Exception { timeout=true; failed(login()); }
    @Test public void cacheConflictDoesNotCreateSession() throws Exception {
        db.applyRemote(() -> db.getWritableDatabase().execSQL("INSERT INTO admin(admin_id,email,full_name,role) VALUES('OTHER',?,'Existing','ADMIN')",new Object[]{EMAIL}));
        failed(login());
    }
    @Test public void inconsistentIdentityDoesNotCreateSession() throws Exception { meId="DIFFERENT"; failed(login()); }
    private void successful(String expectedRole) throws Exception {
        TestLoginActivity activity=login();
        assertEquals(EMAIL,AccessPolicy.email());
        assertEquals(expectedRole,db.getAdminRole(EMAIL));
        assertEquals("new-access",prefs.getAuthToken());
        assertEquals("new-refresh",prefs.getRefreshToken());
        assertEquals("Bearer new-access",meAuthorization);
        assertTrue(db.verifyAdminPassword(EMAIL,enteredPassword));
        try(Cursor c=db.getAdminByEmail(EMAIL)) {
            assertTrue(c.moveToFirst());
            String hash=c.getString(c.getColumnIndexOrThrow("password"));
            assertTrue(hash.startsWith("pbkdf2_sha256$210000$"));
            assertFalse(hash.equals(enteredPassword));
        }
        assertEquals(0,new SQLiteSyncRepository(activity).getPendingCount());
        assertEquals("SUPER_ADMIN".equals(expectedRole),AccessPolicy.can(db,AccessPolicy.Action.ADMIN_MANAGE,null));
        Intent next=Shadows.shadowOf(activity).getNextStartedActivity();
        assertNotNull(next);
        assertEquals(MainActivity.class.getName(),next.getComponent().getClassName());
        assertEquals(expectedRole,next.getStringExtra("USER_ROLE"));
        assertTrue(activity.isFinishing());
    }
    @Test public void adminLoginCachesHashWithoutOutbox() throws Exception { successful("ADMIN"); }
    @Test public void superAdminLoginKeepsServerRole() throws Exception { role="SUPER_ADMIN"; successful(role); }
    @Test public void unknownRoleIsRejected() throws Exception { role="UNKNOWN"; failed(login()); }
    @Test public void missingAccountIdIsRejected() throws Exception { meId=""; failed(login()); }
    @Test public void malformedResponseDoesNotCreateSession() throws Exception { malformed=true; failed(login()); }
    @Test public void unregisteredEmailIsRejected() throws Exception { loginCode=401; failed(login()); assertNull(db.getAdminIdByEmail(EMAIL)); }
    @Test public void expiredMeTokenDoesNotCreateSession() throws Exception { meCode=401; failed(login()); }
    @Test public void accountSwitchReplacesOnlyFullySyncedCacheAndResetsCursor() throws Exception {
        prefs.setServerAccountId("OTHER"); db.setLastSeq(50);
        db.applyRemote(() -> db.getWritableDatabase().execSQL("INSERT INTO students(student_id,full_name) VALUES('KEEP','Keep')"));
        successful("ADMIN"); assertEquals(0,db.getLastSeq()); assertEquals("REMOTE",prefs.getServerAccountId());
        assertFalse(prefs.isAccountTransitionPending());
        try(Cursor c=db.getReadableDatabase().rawQuery("SELECT COUNT(*) FROM students",null)) { assertTrue(c.moveToFirst()); assertEquals(0,c.getInt(0)); }
    }
    @Test public void pendingAdminChangeBlocksCacheOverwrite() throws Exception {
        assertTrue(db.insertAdmin(EMAIL,"test-only-local","Local","","","",null,"","TV5"));
        failed(login());
        assertTrue(db.verifyAdminPassword(EMAIL,"test-only-local"));
        assertEquals(1,new SQLiteSyncRepository(RuntimeEnvironment.getApplication()).getPendingCount());
    }
    @Test public void newServerPasswordWorksAndOldPasswordFails() throws Exception {
        successful("ADMIN");
        AccessPolicy.clearSession(RuntimeEnvironment.getApplication());
        serverPassword="test-only-new-password"; enteredPassword=serverPassword;
        successful("ADMIN");
        assertFalse(db.verifyAdminPassword(EMAIL,SECRET));
        enteredPassword=SECRET;
        String hash;
        try(Cursor c=db.getAdminByEmail(EMAIL)) { assertTrue(c.moveToFirst()); hash=c.getString(c.getColumnIndexOrThrow("password")); }
        AccessPolicy.clearSession(RuntimeEnvironment.getApplication());
        TestLoginActivity rejected=login();
        assertNull(AccessPolicy.email());
        assertFalse(rejected.isFinishing());
        try(Cursor c=db.getAdminByEmail(EMAIL)) { assertTrue(c.moveToFirst()); assertTrue(hash.equals(c.getString(c.getColumnIndexOrThrow("password")))); }
    }
    @Test public void destroyedActivityCannotPublishDelayedLogin() throws Exception {
        meEntered=new java.util.concurrent.CountDownLatch(1); releaseMe=new java.util.concurrent.CountDownLatch(1);
        TestLoginActivity activity=launch();
        long deadline=System.nanoTime()+java.util.concurrent.TimeUnit.SECONDS.toNanos(5);
        while(meEntered.getCount()>0 && System.nanoTime()<deadline) { Shadows.shadowOf(android.os.Looper.getMainLooper()).idle(); Thread.sleep(10); }
        assertEquals(0,meEntered.getCount());
        controller.pause().stop().destroy(); releaseMe.countDown();
        for(int i=0;i<30;i++) { Shadows.shadowOf(android.os.Looper.getMainLooper()).idle(); Thread.sleep(10); }
        assertNull(AccessPolicy.email()); assertNull(db.getAdminIdByEmail(EMAIL)); assertEquals("old-access",prefs.getAuthToken());
    }
    @Test public void sensitiveFailureIsAbsentFromLogcat() throws Exception {
        org.robolectric.shadows.ShadowLog.clear(); timeout=true; failed(login());
        for(org.robolectric.shadows.ShadowLog.LogItem item:org.robolectric.shadows.ShadowLog.getLogs()) {
            assertFalse(item.msg != null && (item.msg.contains(LEAK)||item.msg.contains(SECRET)||item.msg.contains("old-access")||item.msg.contains("new-refresh")));
        }
    }

    @Test public void sameAccountLoginPreservesDomainDataAndCursor() throws Exception {
        prefs.setServerAccountId("REMOTE"); db.setLastSeq(50);
        db.applyRemote(() -> db.getWritableDatabase().execSQL("INSERT INTO students(student_id,full_name) VALUES('KEEP','Keep')"));
        successful("ADMIN"); assertEquals(50,db.getLastSeq());
        try(Cursor c=db.getReadableDatabase().rawQuery("SELECT COUNT(*) FROM students",null)) { assertTrue(c.moveToFirst()); assertEquals(1,c.getInt(0)); }
    }

    @Test public void staleRefreshCannotOverwriteOrClearAnotherVerifiedSession() {
        AuthTokenStore stale = AuthTokenStore.persisted(RuntimeEnvironment.getApplication());
        assertTrue(prefs.saveServerLogin("other-access", "other-refresh", "OTHER"));
        stale.setAuthToken("stale-access"); stale.setRefreshToken("stale-refresh"); stale.clearAuthSession();
        assertEquals("other-access", prefs.getAuthToken());
        assertEquals("other-refresh", prefs.getRefreshToken());
        assertEquals("", stale.getAuthToken());
    }

    @Test public void unsentStudentBlocksAccountSwitchUntilOldAccountCanSync() throws Exception {
        prefs.setServerAccountId("OTHER"); prefs.clearAuthSession();
        db.getWritableDatabase().execSQL("INSERT INTO students(student_id,full_name) VALUES('UNSENT','Keep')");
        TestLoginActivity activity = login();
        assertFalse(activity.isFinishing());
        assertNull(AccessPolicy.email());
        assertEquals("OTHER", prefs.getServerAccountId());
        assertEquals(1, new SQLiteSyncRepository(RuntimeEnvironment.getApplication()).getPendingCount());
        try (Cursor c = db.getReadableDatabase().rawQuery("SELECT COUNT(*) FROM students WHERE student_id='UNSENT'", null)) {
            assertTrue(c.moveToFirst()); assertEquals(1, c.getInt(0));
        }
    }
    @Test public void failedAdminOutboxAlsoBlocksOverwrite() throws Exception {
        assertTrue(db.insertAdmin(EMAIL,"test-only-local","Local","","","",null,"","TV5"));
        SQLiteSyncRepository sync=new SQLiteSyncRepository(RuntimeEnvironment.getApplication());
        sync.markFailed(java.util.Collections.singletonList(sync.getPendingChanges(10).get(0).getChangeId()),"test-only-rejection");
        failed(login()); assertTrue(db.verifyAdminPassword(EMAIL,"test-only-local")); assertEquals(1,sync.getFailedCount());
    }
    @Test public void unknownScopeIsBlockedWithoutRemovingDomainRows() throws Exception {
        db.applyRemote(() -> db.getWritableDatabase().execSQL("INSERT INTO students(student_id,full_name) VALUES('KEEP','Keep')"));
        failed(login());
        try(Cursor c=db.getReadableDatabase().rawQuery("SELECT COUNT(*) FROM students",null)) { assertTrue(c.moveToFirst()); assertEquals(1,c.getInt(0)); }
    }

}
