package com.iritech.irissample;

import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.drawable.GradientDrawable;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.BaseAdapter;
import android.widget.ImageButton;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.io.File;
import java.util.ArrayList;

public class StudentAdapter extends BaseAdapter {

    private Context context;
    private ArrayList<String> studentNames;
    private ArrayList<String> studentIds;
    private ArrayList<String> studentSubjects;
    private ArrayList<String> studentPhotoPaths;
    private OnStudentActionListener listener;

    private int selectedPosition = -1;

    private static final int[] AVATAR_COLORS = {
            0xFF66CFCF, 0xFF4DB6AC, 0xFFFF8A65,
            0xFF7E57C2, 0xFF42A5F5, 0xFFEF5350
    };

    // ĐÃ SỬA: Thêm đầy đủ 3 hàm cần thiết cho Interface lắng nghe
    public interface OnStudentActionListener {
        void onEditClick(String studentId);
        void onDeleteClick(String studentId); // Thêm hàm này để đồng bộ với StudentListActivity
        void onStudentSelected(String studentId);
    }

    public StudentAdapter(Context context,
                          ArrayList<String> studentNames,
                          ArrayList<String> studentIds,
                          ArrayList<String> studentSubjects,
                          OnStudentActionListener listener) {
        this(context, studentNames, studentIds, studentSubjects, null, listener);
    }

    public StudentAdapter(Context context,
                          ArrayList<String> studentNames,
                          ArrayList<String> studentIds,
                          ArrayList<String> studentSubjects,
                          ArrayList<String> studentPhotoPaths,
                          OnStudentActionListener listener) {

        this.context = context;
        this.studentNames = new ArrayList<>(studentNames);
        this.studentIds = new ArrayList<>(studentIds);
        this.studentSubjects = new ArrayList<>(studentSubjects);
        this.studentPhotoPaths = studentPhotoPaths == null ? null : new ArrayList<>(studentPhotoPaths);
        this.listener = listener;
    }

    public boolean updateData(ArrayList<String> names, ArrayList<String> ids, ArrayList<String> subjects, ArrayList<String> photos) {
        if (studentNames.equals(names) && studentIds.equals(ids) && studentSubjects.equals(subjects)
                && java.util.Objects.equals(studentPhotoPaths, photos)) return false;
        String selectedId = selectedPosition >= 0 && selectedPosition < studentIds.size()
                ? studentIds.get(selectedPosition) : null;
        this.studentNames = new ArrayList<>(names);
        this.studentIds = new ArrayList<>(ids);
        this.studentSubjects = new ArrayList<>(subjects);
        this.studentPhotoPaths = photos == null ? null : new ArrayList<>(photos);
        selectedPosition = selectedId == null ? -1 : studentIds.indexOf(selectedId);
        notifyDataSetChanged();
        return true;
    }

    String getStudentId(int position) { return studentIds.get(position); }

    void clearSelection() {
        if (selectedPosition < 0) return;
        selectedPosition = -1;
        notifyDataSetChanged();
    }

    @Override
    public int getCount() {
        return studentNames.size();
    }

    @Override
    public Object getItem(int position) {
        return studentNames.get(position);
    }

    @Override
    public long getItemId(int position) {
        return position;
    }

    @Override
    public View getView(int position, View convertView, ViewGroup parent) {

        ViewHolder holder;

        if (convertView == null) {
            convertView = LayoutInflater.from(context)
                    .inflate(R.layout.item_student, parent, false);

            holder = new ViewHolder();
            holder.layoutRoot = convertView.findViewById(R.id.layoutRoot);
            holder.tvAvatar = convertView.findViewById(R.id.tvAvatar);

            View avatarView = convertView.findViewById(R.id.imgStudentAvatar);
            if (avatarView instanceof ImageView) {
                holder.imgStudentAvatar = (ImageView) avatarView;
            } else {
                holder.imgStudentAvatar = null;
            }

            holder.tvStudentName = convertView.findViewById(R.id.tvStudentName);
            holder.tvStudentCode = convertView.findViewById(R.id.tvStudentCode);
            holder.tvStudentStatus = convertView.findViewById(R.id.tvStudentStatus);
            holder.btnEdit = convertView.findViewById(R.id.btnEdit);

            // ĐÃ SỬA: Tìm thêm nút xóa btnDelete từ giao diện item_student nếu có
            View deleteView = convertView.findViewById(R.id.btnDelete);
            if (deleteView instanceof ImageButton) {
                holder.btnDelete = (ImageButton) deleteView;
            } else {
                holder.btnDelete = null;
            }

            convertView.setTag(holder);
        } else {
            holder = (ViewHolder) convertView.getTag();
        }

        String studentName = studentNames.get(position);
        String studentId = studentIds.get(position);
        String subjectName = studentSubjects.get(position);

        holder.tvStudentName.setText(studentName);
        holder.tvStudentCode.setText(context.getString(R.string.student_code_label, studentId));

        if (position == selectedPosition) {
            holder.layoutRoot.setBackgroundResource(R.drawable.bg_student_selected);
        } else {
            holder.layoutRoot.setBackgroundResource(R.drawable.bg_student_normal);
        }

        holder.tvStudentStatus.setText(subjectName);

        // ================= LOGIC LOAD ẢNH CÓ CACHE (CHỐNG LAG CUỘN) =================
        String photoPath = (studentPhotoPaths != null && position < studentPhotoPaths.size()) ? studentPhotoPaths.get(position) : null;

        Bitmap cachedBmp = (photoPath != null && holder.imgStudentAvatar != null)
                ? ImageCache.loadThumbnail(photoPath, 4) : null;

        if (cachedBmp != null) {
            holder.imgStudentAvatar.setVisibility(View.VISIBLE);
            holder.tvAvatar.setVisibility(View.INVISIBLE);
            holder.imgStudentAvatar.setImageBitmap(cachedBmp);
        } else {
            if (holder.imgStudentAvatar != null) {
                holder.imgStudentAvatar.setVisibility(View.GONE);
            }
            holder.tvAvatar.setVisibility(View.VISIBLE);

            String initials = getInitials(studentName);
            holder.tvAvatar.setText(initials);

            GradientDrawable avatarBg = new GradientDrawable();
            avatarBg.setShape(GradientDrawable.OVAL);
            avatarBg.setColor(AVATAR_COLORS[Math.floorMod(studentName.hashCode(), AVATAR_COLORS.length)]);
            holder.tvAvatar.setBackground(avatarBg);
        }
        // =========================================================================

        holder.layoutRoot.setOnClickListener(v -> {
            selectedPosition = position;
            if (listener != null) {
                listener.onStudentSelected(studentId);
            }
            notifyDataSetChanged();
        });

        holder.btnEdit.setOnClickListener(v -> {
            if (listener != null) {
                listener.onEditClick(studentId);
            }
        });

        // BỔ SUNG: Lắng nghe sự kiện bấm nút Xóa sinh viên
        if (holder.btnDelete != null) {
            holder.btnDelete.setOnClickListener(v -> {
                if (listener != null) {
                    listener.onDeleteClick(studentId);
                }
            });
        }

        return convertView;
    }

    private static class ViewHolder {
        LinearLayout layoutRoot;
        TextView tvAvatar;
        ImageView imgStudentAvatar;
        TextView tvStudentName;
        TextView tvStudentCode;
        TextView tvStudentStatus;
        ImageButton btnEdit;
        ImageButton btnDelete; // Thêm biến đại diện nút xóa trong ViewHolder
    }

    private String getInitials(String name) {
        if (name == null || name.trim().isEmpty()) {
            return "?";
        }
        String[] parts = name.trim().split("\\s+");
        if (parts.length == 1) {
            return parts[0].substring(0, Math.min(2, parts[0].length())).toUpperCase();
        }
        String first = parts[0].substring(0, 1).toUpperCase();
        String last = parts[parts.length - 1].substring(0, 1).toUpperCase();
        return first + last;
    }
}
