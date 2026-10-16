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

typedef struct FlipperGotchiStorageLog FlipperGotchiStorageLog;

FlipperGotchiStorageLog* flippergotchi_storage_log_alloc(Storage* storage);

void flippergotchi_storage_log_free(FlipperGotchiStorageLog* log);

bool flippergotchi_storage_log_ensure_dirs(FlipperGotchiStorageLog* log);

bool flippergotchi_storage_log_open_unique(FlipperGotchiStorageLog* log, const char* prefix);

bool flippergotchi_storage_log_open_unique_ext(
    FlipperGotchiStorageLog* log,
    const char* folder,
    const char* prefix,
    const char* extension);

size_t flippergotchi_storage_log_write(
    FlipperGotchiStorageLog* log,
    const uint8_t* data,
    size_t len);

void flippergotchi_storage_log_close(FlipperGotchiStorageLog* log);

bool flippergotchi_storage_log_is_open(const FlipperGotchiStorageLog* log);

const char* flippergotchi_storage_log_path(const FlipperGotchiStorageLog* log);

size_t flippergotchi_storage_log_bytes_written(const FlipperGotchiStorageLog* log);
