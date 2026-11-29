package com.iritech.irissample;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;

import com.iritech.irissample.adapter.EmailRecipientAdapter;
import com.iritech.irissample.model.EmailRecipient;
import java.util.Arrays;
import org.junit.Test;

public class EmailRecipientAdapterTest {

    @Test
    public void selectedCountMatchesUniqueEmailsSent() {
        EmailRecipient first = selected("QA@example.com");
        EmailRecipient duplicate = selected(" qa@example.com ");
        EmailRecipient another = selected("other@example.com");
        EmailRecipientAdapter adapter = new EmailRecipientAdapter(
                null, Arrays.asList(first, duplicate, another));

        assertEquals(2, adapter.getSelectedCount());
        assertArrayEquals(new String[]{"QA@example.com", "other@example.com"},
                adapter.getSelectedEmails());
    }

    private static EmailRecipient selected(String email) {
        EmailRecipient recipient = new EmailRecipient();
        recipient.setEmailAddress(email);
        recipient.setSelected(true);
        return recipient;
    }
}
