package com.iritech.irissample.sync.worker;

import com.iritech.irissample.sync.api.RetrofitSyncApi;
import com.iritech.irissample.sync.data.AndroidSyncPrefs;
import com.iritech.irissample.sync.data.SQLiteSyncRepository;
import com.iritech.irissample.sync.model.SyncChange;
import com.iritech.irissample.sync.model.SyncPullResponse;
import java.util.HashMap;
import java.util.Map;

/** Reconcile legacy vectors before a scope change can discard a local cache. */
final class FaceSyncRecovery {
    static void prepare(AndroidSyncPrefs prefs, SQLiteSyncRepository repo, boolean photosSupported) throws Exception {
        boolean faces = !prefs.isFaceSyncPrepared();
        boolean photos = photosSupported && !prefs.isPhotoSyncPrepared();
        if (!faces && !photos) return;
        RetrofitSyncApi api = new RetrofitSyncApi(prefs);
        Map<String, SyncChange> students = new HashMap<>();
        long cursor = 0;
        for (int pages = 0; pages < 1000; pages++) {
            SyncPullResponse page = api.pull(cursor, 500);
            if (page == null || page.getChanges() == null) throw new IllegalStateException("Missing sync page");
            for (SyncChange change : page.getChanges()) {
                if ("students".equals(change.getTableName())) students.put(change.getUuid(), change);
            }
            long next = page.getNewSeq();
            if (page.isHasMore() && next <= cursor) throw new IllegalStateException("Sync cursor did not advance");
            cursor = next;
            if (!page.isHasMore()) {
                repo.prepareMediaRecovery(students, faces, photos);
                if (faces) prefs.markFaceSyncPrepared();
                if (photos) prefs.markPhotoSyncPrepared();
                return;
            }
        }
        throw new IllegalStateException("Too many sync pages");
    }
}
