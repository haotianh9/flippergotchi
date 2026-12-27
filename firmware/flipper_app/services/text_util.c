#include "text_util.h"

#include <string.h>

void flippergotchi_json_escape(char* dest, size_t dest_size, const char* src) {
    if(dest_size == 0) return;

    size_t out = 0;
    for(size_t i = 0; src && src[i] != '\0' && out + 1 < dest_size; i++) {
        char c = src[i];
        if((c == '"' || c == '\\') && out + 2 < dest_size) {
            dest[out++] = '\\';
            dest[out++] = c;
        } else if(c >= ' ' && c <= '~') {
            dest[out++] = c;
        } else {
            dest[out++] = '_';
        }
    }

    dest[out] = '\0';
}

void flippergotchi_str_trim(char* text) {
    if(!text) return;

    size_t len = strlen(text);
    while(len > 0 &&
          (text[len - 1] == '\r' || text[len - 1] == '\n' || text[len - 1] == ' ' ||
           text[len - 1] == '\t')) {
        text[--len] = '\0';
    }

    size_t start = 0;
    while(text[start] == ' ' || text[start] == '\t') {
        start++;
    }
    if(start > 0) {
        memmove(text, text + start, strlen(text + start) + 1);
    }
}

bool flippergotchi_str_parse_bool(const char* value) {
    return value &&
           (strcmp(value, "1") == 0 || strcmp(value, "true") == 0 || strcmp(value, "yes") == 0);
}

static void flippergotchi_kv_dispatch_line(
    char* line,
    FlipperGotchiKvCallback callback,
    void* context) {
    flippergotchi_str_trim(line);
    if(line[0] == '\0' || line[0] == '#') return;
    char* eq = strchr(line, '=');
    if(!eq) return;
    *eq = '\0';
    char* key = line;
    char* value = eq + 1;
    flippergotchi_str_trim(key);
    flippergotchi_str_trim(value);
    callback(context, key, value);
}

bool flippergotchi_kv_file_load(
    Storage* storage,
    const char* path,
    FlipperGotchiKvCallback callback,
    void* context) {
    if(!storage || !path || !callback) return false;

    File* file = storage_file_alloc(storage);
    if(!file) return false;

    bool ok = false;
    if(storage_file_open(file, path, FSAM_READ, FSOM_OPEN_EXISTING)) {
        char line[160];
        size_t len = 0;
        char ch = '\0';
        while(storage_file_read(file, &ch, 1) == 1) {
            if(ch == '\r') continue;
            if(ch != '\n') {
                if(len + 1U < sizeof(line)) line[len++] = ch;
                continue;
            }
            line[len] = '\0';
            len = 0;
            flippergotchi_kv_dispatch_line(line, callback, context);
        }
        if(len > 0) {
            line[len] = '\0';
            flippergotchi_kv_dispatch_line(line, callback, context);
        }
        storage_file_close(file);
        ok = true;
    }

    storage_file_free(file);
    return ok;
}

bool flippergotchi_kv_file_save(
    Storage* storage,
    const char* path,
    const char* data,
    size_t len) {
    if(!storage || !path || !data) return false;
    if(!storage_simply_mkdir(storage, EXT_PATH("apps_data"))) return false;
    if(!storage_simply_mkdir(storage, EXT_PATH("apps_data/flippergotchi"))) return false;

    File* file = storage_file_alloc(storage);
    if(!file) return false;

    bool ok = false;
    if(storage_file_open(file, path, FSAM_WRITE, FSOM_CREATE_ALWAYS)) {
        ok = storage_file_write(file, data, len) == len;
        if(ok) storage_file_sync(file);
        storage_file_close(file);
    }

    storage_file_free(file);
    return ok;
}
