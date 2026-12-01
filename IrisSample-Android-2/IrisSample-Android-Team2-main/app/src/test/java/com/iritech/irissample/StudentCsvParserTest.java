package com.iritech.irissample;

import org.junit.Test;
import java.io.BufferedReader;
import java.io.StringReader;
import static org.junit.Assert.*;

public class StudentCsvParserTest {
    private StudentCsvParser.Result parse(String csv) throws Exception {
        return StudentCsvParser.parse(new BufferedReader(new StringReader(csv)));
    }

    @Test public void rejectsDuplicateHeadersIgnoringCaseAndSpaces() throws Exception {
        IllegalArgumentException error = assertThrows(IllegalArgumentException.class,
                () -> parse("student_id,full_name, FULL_NAME \nS1,An,Bình\n"));
        assertEquals("File CSV có cột trùng tên: full_name", error.getMessage());
        assertEquals(error.getMessage(), UserErrorMessages.from(error, "Không thể nhập"));
    }

    @Test public void acceptsDifferentStudentsWithTheSameName() throws Exception {
        StudentCsvParser.Result result = parse("student_id,full_name\nS1,Nguyễn Văn An\nS2,Nguyễn Văn An\n");
        assertEquals(2, result.students.size());
        assertEquals(0, result.skipped);
    }

    @Test public void readsSampleSchemaAndQuotedVietnameseName() throws Exception {
        StudentCsvParser.Result result = parse("student_id,full_name,phone,email,photo_path\n"
                + "SV001,Nguyễn Văn A,0123456789,a@example.com,\n"
                + "SV002,\"Trần, Thị B\",0987654321,b@example.com,avatar.jpg\n");
        assertEquals(2, result.students.size());
        assertEquals("Trần Thị B", result.students.get(1).fullName);
        assertEquals("", result.students.get(0).checkinPassword);
        assertNull(result.students.get(0).photoPath);
        assertEquals("avatar.jpg", result.students.get(1).photoPath);
        assertEquals(0, result.skipped);
    }

    @Test public void skipsBadRowsAndAcceptsHeaderOnly() throws Exception {
        assertEquals(0, parse("student_id,full_name\n").students.size());
        StudentCsvParser.Result result = parse("student_id,full_name\n,Missing id\nS1,\"Unclosed\nS2,Valid\n");
        assertEquals(1, result.students.size());
        assertEquals(2, result.skipped);
    }

    @Test public void rejectsEmptyFileAndMissingRequiredHeader() throws Exception {
        assertThrows(IllegalArgumentException.class, () -> parse(""));
        assertThrows(IllegalArgumentException.class, () -> parse("phone,email\n1,a\n"));
    }

    @Test public void handlesBomReorderedColumnsAndOptionalPassword() throws Exception {
        StudentCsvParser.Result result = parse("\uFEFFfull_name,checkin_password,student_id\n"
                + "\"Đỗ \"\"An\"\"\",1234,SV3\n");
        assertEquals(1, result.students.size());
        assertEquals("Đỗ \"An\"", result.students.get(0).fullName);
        assertEquals("1234", result.students.get(0).checkinPassword);
        assertEquals("SV3", result.students.get(0).studentId);
    }

    @Test public void countsMalformedAndMissingRequiredRowsWithoutDiscardingValidRows() throws Exception {
        StudentCsvParser.Result result = parse("student_id,full_name,phone\n"
                + "S1,Valid,0123456789\nS2,Too few\nS3,\"Bad\"quote,456\nS4,Valid too,0987654321\n");
        assertEquals(2, result.students.size());
        assertEquals(2, result.skipped);
    }

    @Test public void parserRejectsDuplicateIdsInSameFile() throws Exception {
        StudentCsvParser.Result result = parse("student_id,full_name\nS1,First\nS1,Second\n");
        assertEquals(1, result.students.size());
        assertEquals(1, result.skipped);
    }

    @Test public void rejectsInvalidEmailAndPhone() throws Exception {
        StudentCsvParser.Result result = parse("student_id,full_name,email,phone\n"
                + "S1,One,invalid,0123456789\n"
                + "S2,Two,valid@example.com,123\n"
                + "S3,Three,valid@example.com,0123456789\n");
        assertEquals(1, result.students.size());
        assertEquals(2, result.skipped);
    }
    @Test public void exactMod4ExamplesAndPhysicalLineDiagnostics() throws Exception {
        StudentCsvParser.Result result = parse("\uFEFFstudent_id,full_name,phone,email\r\n"
                + "SV300,\"Nguyễn, Văn An\",0912345678,an@gmail.com\r\n"
                + "BAD,Invalid,abc123xyz,test@\r\n"
                + "SV301,  \"Lê \"\"Minh\"\", Khoa\",0912345679,khoa@gmail.com\r\n"
                + "SV300,Duplicate,,\r\n"
                + "X,\"Unclosed\r\n"
                + "SV302,Valid,,\r\n");
        assertEquals(3, result.students.size());
        assertEquals("Nguyễn Văn An", result.students.get(0).fullName);
        assertEquals("Lê \"Minh\" Khoa", result.students.get(1).fullName);
        assertEquals(java.util.Arrays.asList(2, 4, 7), result.lineNumbers);
        assertEquals(3, result.skipped);
        assertTrue(result.errors.get(0).startsWith("Dòng 3:"));
        assertTrue(result.errors.get(1).startsWith("Dòng 5:"));
        assertTrue(result.errors.get(2).startsWith("Dòng 6:"));
    }
    @Test public void tc04To06NormalizeOnlyParsedNameAndKeepHeaderMapping() throws Exception {
        StudentCsvParser.Result result = parse("\uFEFFemail,full_name,student_id,phone,checkin_password\r\n"
                + "an@gmail.com,\"Nguyễn, Văn An\",SV300,0912345678,123456\r\n"
                + "binh@gmail.com,\"Trần; Thị Bình\",SV301,0912345679,234567\r\n"
                + "minh@gmail.com,Lê Văn Minh,SV302,0912345680,345678\r\n"
                + "khoa@gmail.com,\"Lê \"\"Minh\"\", Khoa\",SV303,0912345681,456789\r\n");
        assertEquals(0, result.skipped);
        String[] names = {"Nguyễn Văn An", "Trần Thị Bình", "Lê Văn Minh", "Lê \"Minh\" Khoa"};
        String[] emails = {"an@gmail.com", "binh@gmail.com", "minh@gmail.com", "khoa@gmail.com"};
        String[] phones = {"0912345678", "0912345679", "0912345680", "0912345681"};
        String[] passwords = {"123456", "234567", "345678", "456789"};
        for (int i = 0; i < names.length; i++) {
            assertEquals("SV" + (300 + i), result.students.get(i).studentId);
            assertEquals(names[i], result.students.get(i).fullName);
            assertEquals(emails[i], result.students.get(i).email);
            assertEquals(phones[i], result.students.get(i).phone);
            assertEquals(passwords[i], result.students.get(i).checkinPassword);
        }
    }
    @Test public void malformedRowsAreNeverRepairedAndEmptyNormalizedNameIsRejected() throws Exception {
        StudentCsvParser.Result result = parse("student_id,full_name,phone,email\n"
                + "S1,Nguyễn, Văn An,0912345678,an@gmail.com\n"
                + "S2,\",; ;\",0912345679,binh@gmail.com\n"
                + "S3,\"Trần; Thị Bình\",0912345680,binh@gmail.com\n"
                + "S4,\"Broken\n"
                + "S5,Nguyễn Văn An,0912345681,an@gmail.com\n");
        assertEquals(3, result.skipped);
        assertEquals(2, result.students.size());
        assertEquals("S3", result.students.get(0).studentId);
        assertEquals("S5", result.students.get(1).studentId);
        assertEquals(java.util.Arrays.asList(4, 6), result.lineNumbers);
        assertTrue(result.errors.get(0).startsWith("Dòng 2:"));
        assertTrue(result.errors.get(1).startsWith("Dòng 3:"));
        assertTrue(result.errors.get(2).startsWith("Dòng 5:"));
    }

    @Test public void normalizesFormattedPhoneNumbers() throws Exception {
        StudentCsvParser.Result result = parse("student_id,full_name,phone\n"
                + "S1,One,+84987654321\n"
                + "S2,Two,0987 654 321\n"
                + "S3,Three,0987-654-321\n");
        assertEquals(3, result.students.size());
        assertEquals("0987654321", result.students.get(0).phone);
        assertEquals("0987654321", result.students.get(1).phone);
        assertEquals("0987654321", result.students.get(2).phone);
    }
}
