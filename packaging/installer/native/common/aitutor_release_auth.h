#pragma once

#include <stddef.h>

#if defined(_WIN32)
#define AITUTOR_AUTH_API __declspec(dllexport)
#else
#define AITUTOR_AUTH_API __attribute__((visibility("default")))
#endif

enum AITutorAuthorizationStatus {
    AITUTOR_AUTHORIZED = 0,
    AITUTOR_TRUST_NOT_CONFIGURED = 10,
    AITUTOR_UNKNOWN_KEY = 11,
    AITUTOR_REVOKED_KEY = 12,
    AITUTOR_INVALID_DOCUMENT = 13,
    AITUTOR_INVALID_SIGNATURE = 14,
    AITUTOR_TARGET_MISMATCH = 15,
    AITUTOR_PACKAGE_MISMATCH = 16,
};

#ifdef __cplusplus
extern "C" {
#endif

AITUTOR_AUTH_API int aitutor_authorize_release_v2(
    const unsigned char* document,
    size_t document_size,
    const char* package_path,
    const char* expected_platform,
    const char* expected_architecture,
    const char* expected_variant,
    const char* expected_channel,
    char* release_id_out,
    size_t release_id_capacity,
    char* reason_out,
    size_t reason_capacity);

#ifdef __cplusplus
}
#endif
