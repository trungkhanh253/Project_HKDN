package com.iritech.irissample;

import android.app.Activity;
import android.app.AlertDialog;
import android.database.Cursor;
import android.text.Editable;
import android.text.TextWatcher;
import android.widget.ArrayAdapter;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ListView;
import android.widget.TextView;
import android.widget.Toast;
import com.iritech.irissample.database.StudentRepository;
import com.iritech.irissample.database.face.FaceDatabase;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.Locale;

/** Adds memberships while preserving each existing student's profile. */
final class ExistingStudentEnrollmentDialog {
    private ExistingStudentEnrollmentDialog() { }

    static void show(Activity activity, String subjectId, Runnable onSaved) {
        DatabaseHelper db = DatabaseHelper.getInstance(activity);
        if (!AccessPolicy.can(db, AccessPolicy.Action.STUDENT_EDIT, subjectId)) return;
        String signedInEmail = AccessPolicy.email();
        ArrayList<String> ids = new ArrayList<>();
        ArrayList<String> labels = new ArrayList<>();
        try (Cursor rows = db.getReadableDatabase().rawQuery(
                "SELECT s.student_id,s.full_name FROM students s WHERE NOT EXISTS "
                        + "(SELECT 1 FROM enrollments e WHERE e.student_id=s.student_id AND e.subject_id=?) "
                        + "ORDER BY s.full_name,s.student_id", new String[]{subjectId})) {
            while (rows.moveToNext()) {
                ids.add(rows.getString(0));
                labels.add(rows.getString(1) + "\n" + activity.getString(R.string.student_code_label, rows.getString(0)));
            }
        }
        if (ids.isEmpty()) {
            new AlertDialog.Builder(activity).setTitle(R.string.student_choose_existing)
                    .setMessage(R.string.student_existing_none)
                    .setPositiveButton(android.R.string.ok, null).show();
            return;
        }

        int padding = Math.round(20 * activity.getResources().getDisplayMetrics().density);
        LinearLayout content = new LinearLayout(activity);
        content.setOrientation(LinearLayout.VERTICAL);
        content.setPadding(padding, 0, padding, 0);
        EditText search = new EditText(activity);
        search.setId(android.R.id.input);
        search.setSingleLine(true);
        search.setHint(R.string.student_existing_search);
        content.addView(search, new LinearLayout.LayoutParams(-1, -2));
        TextView empty = new TextView(activity);
        empty.setText(R.string.student_existing_no_match);
        empty.setPadding(0, padding, 0, padding);
        ListView list = new ListView(activity);
        list.setId(android.R.id.list);
        list.setChoiceMode(ListView.CHOICE_MODE_MULTIPLE);
        content.addView(empty, new LinearLayout.LayoutParams(-1, -2));
        content.addView(list, new LinearLayout.LayoutParams(-1,
                Math.round(300 * activity.getResources().getDisplayMetrics().density), 1f));
        list.setEmptyView(empty);
        ArrayList<String> visibleIds = new ArrayList<>();
        ArrayAdapter<String> adapter = new ArrayAdapter<>(activity,
                android.R.layout.simple_list_item_multiple_choice, new ArrayList<>());
        list.setAdapter(adapter);
        HashSet<String> selected = new HashSet<>();
        AlertDialog dialog = new AlertDialog.Builder(activity)
                .setTitle(R.string.student_choose_existing).setView(content)
                .setPositiveButton(R.string.subject_add_students, null)
                .setNegativeButton(android.R.string.cancel, null).create();
        dialog.show();
        android.widget.Button add = dialog.getButton(AlertDialog.BUTTON_POSITIVE);
        add.setEnabled(false);

        Runnable filter = () -> {
            String query = search.getText().toString().trim().toLowerCase(Locale.ROOT);
            visibleIds.clear();
            adapter.clear();
            list.clearChoices();
            for (int i = 0; i < ids.size(); i++) {
                if (labels.get(i).toLowerCase(Locale.ROOT).contains(query)) {
                    visibleIds.add(ids.get(i));
                    adapter.add(labels.get(i));
                }
            }
            adapter.notifyDataSetChanged();
            for (int i = 0; i < visibleIds.size(); i++) {
                list.setItemChecked(i, selected.contains(visibleIds.get(i)));
            }
        };
        list.setOnItemClickListener((parent, view, position, rowId) -> {
            String id = visibleIds.get(position);
            if (!selected.add(id)) selected.remove(id);
            list.setItemChecked(position, selected.contains(id));
            add.setEnabled(!selected.isEmpty());
            add.setText(activity.getString(R.string.student_existing_add_count, selected.size()));
        });
        search.addTextChangedListener(new TextWatcher() {
            public void beforeTextChanged(CharSequence s, int start, int count, int after) { }
            public void onTextChanged(CharSequence s, int start, int before, int count) { filter.run(); }
            public void afterTextChanged(Editable s) { }
        });
        filter.run();
        add.setOnClickListener(view -> {
            ArrayList<String> toEnroll = new ArrayList<>(selected);
            add.setEnabled(false);
            add.setText(R.string.student_existing_saving);
            dialog.getButton(AlertDialog.BUTTON_NEGATIVE).setEnabled(false);
            dialog.setCancelable(false);
            search.setEnabled(false);
            list.setEnabled(false);
            new Thread(() -> {
                try {
                    FaceDatabase database = FaceDatabase.getInstance(activity);
                    StudentRepository students = new StudentRepository(database);
                    // Check the legacy connection before Room takes its write lock.
                    if (!signedInEmail.equals(AccessPolicy.email())
                            || !AccessPolicy.can(db, AccessPolicy.Action.STUDENT_EDIT, subjectId))
                        throw new SecurityException();
                    database.runInTransaction(() -> {
                        if (!signedInEmail.equals(AccessPolicy.email()))
                            throw new SecurityException();
                        for (String id : toEnroll) students.enrollExisting(id, subjectId);
                    });
                    com.iritech.irissample.sync.worker.SyncWorkScheduler.triggerSyncIfServerMode(activity);
                    activity.runOnUiThread(() -> {
                        if (activity.isFinishing() || activity.isDestroyed()) return;
                        dialog.dismiss();
                        onSaved.run();
                        Toast.makeText(activity, activity.getString(R.string.student_existing_added,
                                toEnroll.size()), Toast.LENGTH_SHORT).show();
                    });
                } catch (Exception error) {
                    activity.runOnUiThread(() -> {
                        if (activity.isFinishing() || activity.isDestroyed()) return;
                        dialog.dismiss();
                        Toast.makeText(activity, R.string.student_existing_failed, Toast.LENGTH_LONG).show();
                    });
                }
            }, "enroll-existing-students").start();
        });
    }
}
