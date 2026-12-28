#pragma once

#include <furi.h>
#include <storage/storage.h>

#define FLIPPERGOTCHI_APP_FOLDER EXT_PATH("apps_data/flippergotchi")
#define FLIPPERGOTCHI_LOG_FOLDER FLIPPERGOTCHI_APP_FOLDER "/logs"
#define FLIPPERGOTCHI_TELEMETRY_FOLDER FLIPPERGOTCHI_APP_FOLDER "/telemetry"
#define FLIPPERGOTCHI_WINDOWS_FOLDER FLIPPERGOTCHI_APP_FOLDER "/windows"
#define FLIPPERGOTCHI_ACTIVE_TRIALS_FOLDER FLIPPERGOTCHI_APP_FOLDER "/active_trials"
#define FLIPPERGOTCHI_MODULES_FOLDER FLIPPERGOTCHI_APP_FOLDER "/modules"
#define FLIPPERGOTCHI_RAW_FRAMES_FOLDER FLIPPERGOTCHI_APP_FOLDER "/raw_frames"
#define FLIPPERGOTCHI_SESSION_INDEX_FILE FLIPPERGOTCHI_APP_FOLDER "/session_index.txt"
#define FLIPPERGOTCHI_MAX_LOG_INDEX (10000)
/** One SD sector write-coalescing buffer to avoid per-chunk FatFs RPC stalls. */
#define FLIPPERGOTCHI_STORAGE_LOG_BUFFER_SIZE (512U)

typedef struct FlipperGotchiStorageLog FlipperGotchiStorageLog;

FlipperGotchiStorageLog* flippergotchi_storage_log_alloc(Storage* storage);

void flippergotchi_storage_log_free(FlipperGotchiStorageLog* log);

bool flippergotchi_storage_log_ensure_dirs(FlipperGotchiStorageLog* log);

/** Session-index hint helpers. A tiny persisted counter removes the per-folder
    existence-scan from every action start; the caller still checks the hint
    against all session artifacts before overwriting anything. */
uint32_t flippergotchi_storage_log_next_session_index(FlipperGotchiStorageLog* log);
bool flippergotchi_storage_log_set_next_session_index(
    FlipperGotchiStorageLog* log,
    uint32_t index);
bool flippergotchi_storage_log_exists_at(
    const FlipperGotchiStorageLog* log,
    const char* folder,
    const char* prefix,
    const char* extension,
    uint32_t index);
bool flippergotchi_storage_log_open_at(
    FlipperGotchiStorageLog* log,
    const char* folder,
    const char* prefix,
    const char* extension,
    uint32_t index);

size_t flippergotchi_storage_log_write(
    FlipperGotchiStorageLog* log,
    const uint8_t* data,
    size_t len);

bool flippergotchi_storage_log_flush(FlipperGotchiStorageLog* log);

void flippergotchi_storage_log_close(FlipperGotchiStorageLog* log);

bool flippergotchi_storage_log_is_open(const FlipperGotchiStorageLog* log);

const char* flippergotchi_storage_log_path(const FlipperGotchiStorageLog* log);

size_t flippergotchi_storage_log_bytes_written(const FlipperGotchiStorageLog* log);
