package com.iritech.irissample;

import org.junit.Test;
import java.io.BufferedReader;
import java.io.StringReader;
import java.util.HashMap;
import java.util.Locale;
import java.util.Map;

import static org.junit.Assert.*;

public class SubjectCsvHeaderTest {

    @Test
    public void testSwappedHeaderMapping() throws Exception {
        String csvContent = "subject_name,subject_id,time_slot\n" +
                "Mon doi chung TC39,QA39BASE01,Thu 2 - Ca 1\n";

        BufferedReader reader = new BufferedReader(new StringReader(csvContent));
        String headerLine = reader.readLine();
        assertNotNull(headerLine);

        String[] headerCols = headerLine.split(",", -1);
        Map<String, Integer> headerIndexMap = new HashMap<>();
        for (int i = 0; i < headerCols.length; i++) {
            String colName = headerCols[i].trim().toLowerCase(Locale.ROOT);
            headerIndexMap.put(colName, i);
        }

        assertTrue(headerIndexMap.containsKey("subject_id"));
        assertTrue(headerIndexMap.containsKey("subject_name"));

        int idxSubjectId = headerIndexMap.get("subject_id");
        int idxSubjectName = headerIndexMap.get("subject_name");
        int idxTimeSlot = headerIndexMap.get("time_slot");

        assertEquals(1, idxSubjectId);
        assertEquals(0, idxSubjectName);
        assertEquals(2, idxTimeSlot);

        String dataLine = reader.readLine();
        assertNotNull(dataLine);

        String[] tokens = dataLine.split(",", -1);
        String subjectId = tokens[idxSubjectId].trim();
        String subjectName = tokens[idxSubjectName].trim();
        String timeSlot = tokens[idxTimeSlot].trim();

        assertEquals("QA39BASE01", subjectId);
        assertEquals("Mon doi chung TC39", subjectName);
        assertEquals("Thu 2 - Ca 1", timeSlot);
    }

    @Test
    public void testMissingRequiredHeader() throws Exception {
        String csvContent = "subject_title,schedule\n" +
                "Mon doi chung TC39,Thu 2 - Ca 1\n";

        BufferedReader reader = new BufferedReader(new StringReader(csvContent));
        String headerLine = reader.readLine();
        assertNotNull(headerLine);

        String[] headerCols = headerLine.split(",", -1);
        Map<String, Integer> headerIndexMap = new HashMap<>();
        for (int i = 0; i < headerCols.length; i++) {
            String colName = headerCols[i].trim().toLowerCase(Locale.ROOT);
            headerIndexMap.put(colName, i);
        }

        boolean isValidHeader = headerIndexMap.containsKey("subject_id") && headerIndexMap.containsKey("subject_name");
        assertFalse(isValidHeader);
    }
}
