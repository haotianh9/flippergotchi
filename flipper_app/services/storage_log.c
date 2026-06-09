#include "storage_log.h"

#include <stdio.h>

#define FLIPPERGOTCHI_LOG_PATH_SIZE (128)
#define FLIPPERGOTCHI_MAX_LOG_INDEX (10000)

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

bool flippergotchi_storage_log_open_unique_ext(
    FlipperGotchiStorageLog* log,
    const char* folder,
    const char* prefix,
    const char* extension) {
    if(!log || !folder || !prefix || !extension) return false;

    flippergotchi_storage_log_close(log);

    for(uint32_t i = 0; i < FLIPPERGOTCHI_MAX_LOG_INDEX; i++) {
        int written = snprintf(
            log->path,
            sizeof(log->path),
            "%s/%s_%lu.%s",
            folder,
            prefix,
            (unsigned long)i,
            extension);
        if(written < 0 || (size_t)written >= sizeof(log->path)) return false;

        if(!storage_file_exists(log->storage, log->path)) {
            bool opened = storage_file_open(log->file, log->path, FSAM_WRITE, FSOM_CREATE_ALWAYS);
            if(opened) {
                log->bytes_written = 0;
            } else {
                log->path[0] = '\0';
            }
            return opened;
        }
    }

    log->path[0] = '\0';
    return false;
}

bool flippergotchi_storage_log_open_unique(FlipperGotchiStorageLog* log, const char* prefix) {
    return flippergotchi_storage_log_open_unique_ext(
        log, FLIPPERGOTCHI_LOG_FOLDER, prefix, "log");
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
