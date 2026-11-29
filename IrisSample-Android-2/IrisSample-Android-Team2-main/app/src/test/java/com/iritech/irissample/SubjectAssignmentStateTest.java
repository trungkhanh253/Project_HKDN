package com.iritech.irissample;

import static org.junit.Assert.assertTrue;

import com.iritech.irissample.model.SubjectWithSchedules;
import org.junit.Test;

public class SubjectAssignmentStateTest {
    @Test public void instructorIdMeansAssignedEvenWhenRemoteStatusIsStale() {
        SubjectWithSchedules subject = new SubjectWithSchedules(
                "M1", "Mon Test", null, null, "ADM_001", "UNASSIGNED", "Lecturer", null);
        assertTrue(subject.isAssigned());
    }
}
