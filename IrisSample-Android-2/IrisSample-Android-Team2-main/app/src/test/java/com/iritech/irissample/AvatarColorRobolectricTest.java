package com.iritech.irissample;

import android.widget.FrameLayout;
import java.util.ArrayList;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 29)
public class AvatarColorRobolectricTest {
    @Test public void whitespaceOnlyNameUsesFallbackInitial() {
        assertEquals("?", InitialsAvatarHelper.getInitials("   "));
    }

    @Test public void nameWithMinimumHashCodeCanRenderBothAvatars() {
        String name = new String(new char[]{'A', 0, 18, 20, 5, 18, 5, 23});
        assertEquals(Integer.MIN_VALUE, name.hashCode());

        assertNotNull(InitialsAvatarHelper.generateAvatar(name, 32));
        ArrayList<String> names = new ArrayList<>();
        names.add(name);
        ArrayList<String> ids = new ArrayList<>();
        ids.add("S1");
        ArrayList<String> subjects = new ArrayList<>();
        subjects.add("Test");
        RuntimeEnvironment.getApplication().setTheme(R.style.AppTheme);
        StudentAdapter adapter = new StudentAdapter(RuntimeEnvironment.getApplication(),
                names, ids, subjects, null);
        assertNotNull(adapter.getView(0, null, new FrameLayout(RuntimeEnvironment.getApplication())));
    }
}
