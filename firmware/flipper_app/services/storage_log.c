#include "storage_log.h"

#include <stdio.h>
#include <stdlib.h>

#define FLIPPERGOTCHI_LOG_PATH_SIZE (128)

struct FlipperGotchiStorageLog {
    Storage* storage;
    File* file;
    char path[FLIPPERGOTCHI_LOG_PATH_SIZE];
    size_t bytes_written;
};

FlipperGotchiStorageLog* flippergotchi_storage_log_alloc(Storage* storage) {
    if(!storage) return NULL;

    FlipperGotchiStorageLog* log = malloc(sizeof(FlipperGotchiStorageLog));
    if(!log) return NULL;

    log->storage = storage;
    log->file = storage_file_alloc(storage);
    log->path[0] = '\0';
    log->bytes_written = 0;

    if(!log->file) {
        free(log);
        return NULL;
    }

    return log;
}

void flippergotchi_storage_log_free(FlipperGotchiStorageLog* log) {
    if(!log) return;

    flippergotchi_storage_log_close(log);

    if(log->file) {
        storage_file_free(log->file);
    }

    free(log);
}

bool flippergotchi_storage_log_ensure_dirs(FlipperGotchiStorageLog* log) {
    if(!log) return false;

    return storage_simply_mkdir(log->storage, EXT_PATH("apps_data")) &&
           storage_simply_mkdir(log->storage, FLIPPERGOTCHI_APP_FOLDER) &&
           storage_simply_mkdir(log->storage, FLIPPERGOTCHI_LOG_FOLDER) &&
           storage_simply_mkdir(log->storage, FLIPPERGOTCHI_TELEMETRY_FOLDER) &&
           storage_simply_mkdir(log->storage, FLIPPERGOTCHI_WINDOWS_FOLDER) &&
           storage_simply_mkdir(log->storage, FLIPPERGOTCHI_MODULES_FOLDER) &&
           storage_simply_mkdir(log->storage, FLIPPERGOTCHI_ACTIVE_TRIALS_FOLDER) &&
           storage_simply_mkdir(log->storage, FLIPPERGOTCHI_RAW_FRAMES_FOLDER);
}

static bool storage_log_set_path(
    FlipperGotchiStorageLog* log,
    const char* folder,
    const char* prefix,
    const char* extension,
    uint32_t index) {
    int written = snprintf(
        log->path,
        sizeof(log->path),
        "%s/%s_%lu.%s",
        folder,
        prefix,
        (unsigned long)index,
        extension);
    return written >= 0 && (size_t)written < sizeof(log->path);
}

/* The old linear scan issued one storage RPC per existing session. At session
   ~200 that delayed Walk Survey's first event by ~15 s. Session indices are
   allocated contiguously, so find the first free slot with a binary search,
   then walk forward only if the directory has gaps. */
static uint32_t storage_log_find_free_index(
    FlipperGotchiStorageLog* log,
    const char* folder,
    const char* prefix,
    const char* extension) {
    uint32_t low = 0;
    uint32_t high = FLIPPERGOTCHI_MAX_LOG_INDEX;
    while(low < high) {
        uint32_t mid = low + (high - low) / 2;
        if(!storage_log_set_path(log, folder, prefix, extension, mid)) {
            return FLIPPERGOTCHI_MAX_LOG_INDEX;
        }
        if(storage_file_exists(log->storage, log->path)) {
            low = mid + 1;
        } else {
            high = mid;
        }
    }
    while(low < FLIPPERGOTCHI_MAX_LOG_INDEX) {
        if(!storage_log_set_path(log, folder, prefix, extension, low)) {
            return FLIPPERGOTCHI_MAX_LOG_INDEX;
        }
        if(!storage_file_exists(log->storage, log->path)) return low;
        low++;
    }
    return FLIPPERGOTCHI_MAX_LOG_INDEX;
}

bool flippergotchi_storage_log_open_unique_ext(
    FlipperGotchiStorageLog* log,
    const char* folder,
    const char* prefix,
    const char* extension) {
    if(!log || !folder || !prefix || !extension) return false;

    flippergotchi_storage_log_close(log);

    uint32_t index =
        storage_log_find_free_index(log, folder, prefix, extension);
    if(index >= FLIPPERGOTCHI_MAX_LOG_INDEX ||
       !storage_log_set_path(log, folder, prefix, extension, index)) {
        log->path[0] = '\0';
        return false;
    }

    bool opened = storage_file_open(log->file, log->path, FSAM_WRITE, FSOM_CREATE_ALWAYS);
    if(opened) {
        log->bytes_written = 0;
    } else {
        log->path[0] = '\0';
    }
    return opened;
}

uint32_t flippergotchi_storage_log_next_session_index(FlipperGotchiStorageLog* log) {
    if(!log) return FLIPPERGOTCHI_MAX_LOG_INDEX;

    char buffer[16] = {0};
    File* file = storage_file_alloc(log->storage);
    if(!file) return FLIPPERGOTCHI_MAX_LOG_INDEX;

    uint32_t hint = FLIPPERGOTCHI_MAX_LOG_INDEX;
    if(storage_file_open(file, FLIPPERGOTCHI_SESSION_INDEX_FILE, FSAM_READ, FSOM_OPEN_EXISTING)) {
        size_t len = storage_file_read(file, buffer, sizeof(buffer) - 1);
        storage_file_close(file);
        if(len > 0) {
            buffer[len] = '\0';
            char* end = NULL;
            unsigned long parsed = strtoul(buffer, &end, 10);
            if(end != buffer && parsed < FLIPPERGOTCHI_MAX_LOG_INDEX) {
                hint = (uint32_t)parsed;
            }
        }
    }
    storage_file_free(file);

    if(hint < FLIPPERGOTCHI_MAX_LOG_INDEX) return hint;

    /* No usable hint (first run after upgrade or a corrupt counter): fall back
       to the previous per-folder scan once. */
    return storage_log_find_free_index(
        log, FLIPPERGOTCHI_LOG_FOLDER, "session", "log");
}

bool flippergotchi_storage_log_set_next_session_index(
    FlipperGotchiStorageLog* log,
    uint32_t index) {
    if(!log || index >= FLIPPERGOTCHI_MAX_LOG_INDEX) return false;

    char buffer[16] = {0};
    int written = snprintf(buffer, sizeof(buffer), "%lu", (unsigned long)index);
    if(written < 0 || (size_t)written >= sizeof(buffer)) return false;

    File* file = storage_file_alloc(log->storage);
    if(!file) return false;

    bool ok = storage_file_open(
                  file, FLIPPERGOTCHI_SESSION_INDEX_FILE, FSAM_WRITE, FSOM_CREATE_ALWAYS) &&
              storage_file_write(file, buffer, (size_t)written) == (size_t)written;
    if(storage_file_is_open(file)) storage_file_close(file);
    storage_file_free(file);
    return ok;
}

bool flippergotchi_storage_log_exists_at(
    const FlipperGotchiStorageLog* log,
    const char* folder,
    const char* prefix,
    const char* extension,
    uint32_t index) {
    if(!log || !folder || !prefix || !extension) return true;

    char path[FLIPPERGOTCHI_LOG_PATH_SIZE] = {0};
    int written = snprintf(
        path,
        sizeof(path),
        "%s/%s_%lu.%s",
        folder,
        prefix,
        (unsigned long)index,
        extension);
    if(written < 0 || (size_t)written >= sizeof(path)) return true;
    return storage_file_exists(log->storage, path);
}

bool flippergotchi_storage_log_open_at(
    FlipperGotchiStorageLog* log,
    const char* folder,
    const char* prefix,
    const char* extension,
    uint32_t index) {
    if(!log || !folder || !prefix || !extension || index >= FLIPPERGOTCHI_MAX_LOG_INDEX) {
        return false;
    }

    flippergotchi_storage_log_close(log);
    if(!storage_log_set_path(log, folder, prefix, extension, index)) {
        log->path[0] = '\0';
        return false;
    }

    bool opened = storage_file_open(log->file, log->path, FSAM_WRITE, FSOM_CREATE_ALWAYS);
    if(opened) {
        log->bytes_written = 0;
    } else {
        log->path[0] = '\0';
    }
    return opened;
}

size_t flippergotchi_storage_log_write(
    FlipperGotchiStorageLog* log,
    const uint8_t* data,
    size_t len) {
    if(!log || !data || !storage_file_is_open(log->file)) return 0;

    size_t written = storage_file_write(log->file, data, len);
    log->bytes_written += written;
    return written;
}

void flippergotchi_storage_log_close(FlipperGotchiStorageLog* log) {
    if(!log || !log->file || !storage_file_is_open(log->file)) return;

    storage_file_sync(log->file);
    storage_file_close(log->file);
}

bool flippergotchi_storage_log_is_open(const FlipperGotchiStorageLog* log) {
    return log && log->file && storage_file_is_open(log->file);
}

const char* flippergotchi_storage_log_path(const FlipperGotchiStorageLog* log) {
    return log ? log->path : "";
}

size_t flippergotchi_storage_log_bytes_written(const FlipperGotchiStorageLog* log) {
    return log ? log->bytes_written : 0;
}
