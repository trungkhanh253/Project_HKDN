package com.iritech.irissample;

import android.graphics.Bitmap;
import android.graphics.drawable.Drawable;
import android.widget.ImageView;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.util.concurrent.ExecutorService;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;
import org.robolectric.annotation.GraphicsMode;
import static org.junit.Assert.*;

/** Exercise avatar rendering without initializing unrelated native face recognition. */
@RunWith(RobolectricTestRunner.class)
@Config(sdk = 29)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
public class StudentAvatarRefreshRobolectricTest {
    private void assertReplacedByPlaceholder(String nextPath) throws Exception {
        AddStudentActivity activity = Robolectric.buildActivity(AddStudentActivity.class).get();
        ImageView view = new ImageView(activity);
        Bitmap previous = Bitmap.createBitmap(8, 8, Bitmap.Config.ARGB_8888);
        previous.eraseColor(0xffff0000);
        view.setImageBitmap(previous);
        Drawable oldAvatar = view.getDrawable();
        Field image = AddStudentActivity.class.getDeclaredField("imgAvatar");
        image.setAccessible(true);
        image.set(activity, view);
        Field path = AddStudentActivity.class.getDeclaredField("selectedPhotoPath");
        path.setAccessible(true);
        path.set(activity, nextPath);
        Method refresh = AddStudentActivity.class.getDeclaredMethod("showPhoto");
        refresh.setAccessible(true);
        try {
            refresh.invoke(activity);
            assertNotSame("The previous avatar remained visible", oldAvatar, view.getDrawable());
            assertNotNull("Show the avatar placeholder", view.getDrawable());
        } finally {
            Field worker = AddStudentActivity.class.getDeclaredField("worker");
            worker.setAccessible(true);
            ((ExecutorService) worker.get(activity)).shutdownNow();
            previous.recycle();
        }
    }

    @Test public void remoteRemovalClearsThePreviouslyRenderedAvatar() throws Exception {
        assertReplacedByPlaceholder(null);
    }

    @Test public void unavailableReplacementDoesNotLeaveTheOldAvatarVisible() throws Exception {
        assertReplacedByPlaceholder("/missing-photo-sync-avatar.jpg");
    }
}
