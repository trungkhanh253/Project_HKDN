package com.iritech.irissample;

import static org.junit.Assert.assertEquals;
import org.junit.Test;

public class AccessPolicyTest {
    @Test public void everyActionDeniesUnknownAndStudentAccounts() {
        for (AccessPolicy.Action action : AccessPolicy.Action.values()) {
            assertEquals(AccessPolicy.Decision.DENY, AccessPolicy.decide(null, action, false));
            assertEquals(AccessPolicy.Decision.DENY, AccessPolicy.decide("STUDENT", action, true));
            assertEquals(AccessPolicy.Decision.DENY, AccessPolicy.decide("UNKNOWN", action, true));
        }
    }

    @Test public void teacherCanUseDashboardStudentAndDemoMenus() {
        for (AccessPolicy.Action action : AccessPolicy.Action.values()) {
            AccessPolicy.Decision expected = action == AccessPolicy.Action.PROFILE
                    || action == AccessPolicy.Action.SUBJECT_CREATE
                    || action == AccessPolicy.Action.SUBJECT_LIST
                    || action == AccessPolicy.Action.STUDENT_GLOBAL_VIEW
                    || action == AccessPolicy.Action.DEMO
                    ? AccessPolicy.Decision.ALLOW
                    : action == AccessPolicy.Action.SUBJECT_VIEW
                    || action == AccessPolicy.Action.SUBJECT_EDIT
                    || action == AccessPolicy.Action.STUDENT_VIEW
                    || action == AccessPolicy.Action.STUDENT_EDIT
                    || action == AccessPolicy.Action.STUDENT_IMPORT
                    || action == AccessPolicy.Action.STUDENT_UNENROLL
                    || action == AccessPolicy.Action.ATTENDANCE
                    ? AccessPolicy.Decision.OWN_ONLY : AccessPolicy.Decision.DENY;
            assertEquals(action.name(), expected, AccessPolicy.decide("ADMIN", action, false));
        }
    }

    @Test public void superAdminCanManageAllIncludingEmail() {
        for (AccessPolicy.Action action : AccessPolicy.Action.values()) {
            assertEquals(action.name(), AccessPolicy.Decision.ALLOW,
                    AccessPolicy.decide("SUPER_ADMIN", action, false));
        }
    }
}
