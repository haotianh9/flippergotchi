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
