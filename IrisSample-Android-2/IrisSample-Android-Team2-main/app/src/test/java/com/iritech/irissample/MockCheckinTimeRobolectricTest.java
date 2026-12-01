package com.iritech.irissample;

import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 29)
public class MockCheckinTimeRobolectricTest {
    @Test public void acceptsOnlyRealClockTimes() {
        assertTrue(MockCheckinActivity.isValidCheckinTime("00:00"));
        assertTrue(MockCheckinActivity.isValidCheckinTime("23:59"));
        assertFalse(MockCheckinActivity.isValidCheckinTime("24:00"));
        assertFalse(MockCheckinActivity.isValidCheckinTime("99:99"));
        assertFalse(MockCheckinActivity.isValidCheckinTime("abc"));
        assertFalse(MockCheckinActivity.isValidCheckinTime(""));
    }
}
