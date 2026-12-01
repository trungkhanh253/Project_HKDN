package com.iritech.irissample;

import android.app.Activity;
import android.os.Looper;
import org.junit.*;
import org.junit.runner.RunWith;
import org.robolectric.*;
import org.robolectric.annotation.Config;
import org.robolectric.android.controller.ActivityController;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 34)
public class CheckinAuthenticationRobolectricTest {
    @Before public void setup() { DatabaseHelper.resetInstance(); RuntimeEnvironment.getApplication().deleteDatabase("attendance.db"); }
    @After public void cleanup() { DatabaseHelper.resetInstance(); RuntimeEnvironment.getApplication().deleteDatabase("attendance.db"); }
    private void drainWorker() throws Exception {
        java.lang.reflect.Field field = CheckinAuthentication.class.getDeclaredField("WORKER"); field.setAccessible(true);
        ((ExecutorService) field.get(null)).submit(() -> {}).get(30, TimeUnit.SECONDS);
    }
    @Test public void verificationDoesNotBlockMainAndReturnsOnMain() throws Exception {
        ActivityController<Activity> controller = Robolectric.buildActivity(Activity.class).setup();
        AtomicInteger called = new AtomicInteger();
        CheckinAuthentication.verify(controller.get(), DatabaseHelper.getInstance(controller.get()), "missing", "123456", name -> {
            assertEquals(Looper.getMainLooper(), Looper.myLooper()); assertNull(name); called.incrementAndGet();
        });
        assertEquals(0, called.get()); drainWorker(); Shadows.shadowOf(Looper.getMainLooper()).idle();
        assertEquals(1, called.get()); controller.pause().stop().destroy();
    }
    @Test public void destroyedActivityCannotReceiveCompletion() throws Exception {
        ActivityController<Activity> controller = Robolectric.buildActivity(Activity.class).setup();
        AtomicInteger called = new AtomicInteger();
        CheckinAuthentication.verify(controller.get(), DatabaseHelper.getInstance(controller.get()), "missing", "123456", name -> called.incrementAndGet());
        controller.pause().stop().destroy(); drainWorker(); Shadows.shadowOf(Looper.getMainLooper()).idle();
        assertEquals(0, called.get());
    }
}
