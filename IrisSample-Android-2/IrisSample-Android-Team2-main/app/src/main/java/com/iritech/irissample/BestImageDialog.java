package com.iritech.irissample;

import android.app.Dialog;
import android.content.Context;
import android.graphics.Bitmap;
import android.os.Bundle;
import android.view.View;
import android.widget.Button;
import android.widget.ImageView;
import android.widget.TextView;

import androidx.annotation.NonNull;

public class BestImageDialog extends Dialog {
    private ImageView mLeftBestImage;
    private ImageView mRightBestImage;
    private ImageView mUnknownBestImage;
    private TextView mTvResultMessage;

    private Bitmap mLeftBitmap;
    private Bitmap mRightBitmap;
    private Bitmap mUnknownBitmap;
    private String mMessage;

    public BestImageDialog(@NonNull Context context) {
        super(context);
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.best_image_dialog);
        mLeftBestImage = findViewById(R.id.left_best_img);
        mRightBestImage = findViewById(R.id.right_best_img);
        mUnknownBestImage = findViewById(R.id.unknown_best_img);
        Button mOKButton = findViewById(R.id.bt_ok);
        if (mOKButton != null) {
            mOKButton.setOnClickListener(new View.OnClickListener() {
                @Override
                public void onClick(View v) {
                    dismiss();
                }
            });
        }
        mTvResultMessage = findViewById(R.id.tv_result_msg);

        applyPendingImages();
        applyPendingMessage();
    }

    public void setBestImages(Bitmap left, Bitmap right, Bitmap unknown) {
        mLeftBitmap = left;
        mRightBitmap = right;
        mUnknownBitmap = unknown;
        if (mLeftBestImage != null) {
            applyPendingImages();
        }
    }

    private void applyPendingImages() {
        if (mLeftBestImage != null) {
            if (mLeftBitmap != null) {
                mLeftBestImage.setVisibility(View.VISIBLE);
                mLeftBestImage.setImageBitmap(mLeftBitmap);
            } else {
                mLeftBestImage.setVisibility(View.GONE);
            }
        }
        if (mRightBestImage != null) {
            if (mRightBitmap != null) {
                mRightBestImage.setVisibility(View.VISIBLE);
                mRightBestImage.setImageBitmap(mRightBitmap);
            } else {
                mRightBestImage.setVisibility(View.GONE);
            }
        }
        if (mUnknownBestImage != null) {
            if (mUnknownBitmap != null) {
                mUnknownBestImage.setVisibility(View.VISIBLE);
                mUnknownBestImage.setImageBitmap(mUnknownBitmap);
            } else {
                mUnknownBestImage.setVisibility(View.GONE);
            }
        }
    }

    public void setMessage(String msg) {
        mMessage = msg;
        if (mTvResultMessage != null) {
            applyPendingMessage();
        }
    }

    private void applyPendingMessage() {
        if (mTvResultMessage != null && mMessage != null) {
            mTvResultMessage.setText(mMessage);
        }
    }
}
