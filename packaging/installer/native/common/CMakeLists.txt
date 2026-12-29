cmake_minimum_required(VERSION 3.21)
project(aitutor_release_auth LANGUAGES CXX)

if(POLICY CMP0135)
  cmake_policy(SET CMP0135 NEW)
endif()

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

set(AITUTOR_RELEASE_KEY_ID "" CACHE STRING "Approved production Ed25519 release key ID")
set(AITUTOR_RELEASE_PUBLIC_KEY_HEX "" CACHE STRING "Approved production Ed25519 public key, lowercase hex")
if((AITUTOR_RELEASE_KEY_ID STREQUAL "" AND NOT AITUTOR_RELEASE_PUBLIC_KEY_HEX STREQUAL "") OR
   (NOT AITUTOR_RELEASE_KEY_ID STREQUAL "" AND AITUTOR_RELEASE_PUBLIC_KEY_HEX STREQUAL ""))
  message(FATAL_ERROR "Production release key ID and public key must be configured together")
endif()
if(NOT AITUTOR_RELEASE_KEY_ID STREQUAL "")
  string(LENGTH "${AITUTOR_RELEASE_KEY_ID}" _aitutor_key_id_length)
  string(LENGTH "${AITUTOR_RELEASE_PUBLIC_KEY_HEX}" _aitutor_public_key_hex_length)
  if(_aitutor_key_id_length LESS 1 OR _aitutor_key_id_length GREATER 64 OR
     NOT AITUTOR_RELEASE_KEY_ID MATCHES "^[a-z0-9._-]+$" OR
     NOT _aitutor_public_key_hex_length EQUAL 64 OR
     NOT AITUTOR_RELEASE_PUBLIC_KEY_HEX MATCHES "^[0-9a-fA-F]+$")
    message(FATAL_ERROR "Production release trust key configuration is malformed")
  endif()
endif()

if(WIN32)
  include(FetchContent)
  include(ExternalProject)

  # Pin the upstream source archives by content, not by a moving branch or
  # installer. The hashes match the previously selected dependency versions.
  FetchContent_Declare(nlohmann_json
    URL https://github.com/nlohmann/json/archive/refs/tags/v3.12.0.tar.gz
    URL_HASH SHA512=6cc1e86261f8fac21cc17a33da3b6b3c3cd5c116755651642af3c9e99bb3538fd42c1bd50397a77c8fb6821bc62d90e6b91bcdde77a78f58f2416c62fc53b97d
  )
  set(JSON_BuildTests OFF CACHE BOOL "" FORCE)
  set(JSON_Install OFF CACHE BOOL "" FORCE)
  FetchContent_MakeAvailable(nlohmann_json)

  if(CMAKE_GENERATOR MATCHES "Visual Studio")
    set(AITUTOR_MSBUILD "${CMAKE_MAKE_PROGRAM}")
  else()
    find_program(AITUTOR_MSBUILD NAMES MSBuild.exe msbuild REQUIRED)
  endif()
  if(CMAKE_CXX_COMPILER_VERSION VERSION_GREATER_EQUAL "19.50")
    set(_aitutor_msbuild_toolset v145)
  else()
    set(_aitutor_msbuild_toolset v143)
  endif()

  set(_aitutor_sodium_source "${CMAKE_CURRENT_BINARY_DIR}/libsodium/src")
  set(_aitutor_sodium_ep_prefix "${CMAKE_CURRENT_BINARY_DIR}/libsodium/external")
  set(_aitutor_sodium_output "${CMAKE_CURRENT_BINARY_DIR}/libsodium/lib")
  set(_aitutor_sodium_intermediate "${CMAKE_CURRENT_BINARY_DIR}/libsodium/obj")
  set(_aitutor_sodium_include "${CMAKE_CURRENT_BINARY_DIR}/libsodium/include")
  set(_aitutor_sodium_library "${_aitutor_sodium_output}/libsodium.lib")
  file(MAKE_DIRECTORY "${_aitutor_sodium_output}" "${_aitutor_sodium_include}")

  # libsodium has no upstream CMake build. Use its pinned MSVC project while
  # CMake manages acquisition and build ordering. CMake extracts the pinned
  # .tar.gz; no 7-Zip tool is involved.
  ExternalProject_Add(aitutor_libsodium_external
    PREFIX "${_aitutor_sodium_ep_prefix}"
    URL https://github.com/jedisct1/libsodium/archive/refs/tags/1.0.23-RELEASE.tar.gz
    URL_HASH SHA512=9e4c3eba7145118aebcc776a3c6ed6292b8fb65d0ac5f3bd07d15886d3f817af5b35ba57e54b75bc1231a509a41fa5042ca78ae417ce850d1bb118b6a9fe68b6
    SOURCE_DIR "${_aitutor_sodium_source}"
    CONFIGURE_COMMAND ""
    BUILD_COMMAND
      "${AITUTOR_MSBUILD}"
      "${_aitutor_sodium_source}/builds/msvc/vs2022/libsodium/libsodium.vcxproj"
      /m /nologo
      /p:Configuration=ReleaseLIB
      /p:Platform=x64
      "/p:PlatformToolset=${_aitutor_msbuild_toolset}"
      /p:TrackFileAccess=false
      "/p:OutDir=${_aitutor_sodium_output}/"
      "/p:IntDir=${_aitutor_sodium_intermediate}/"
    INSTALL_COMMAND
      "${CMAKE_COMMAND}" -E copy_directory
      "${_aitutor_sodium_source}/src/libsodium/include" "${_aitutor_sodium_include}"
      COMMAND "${CMAKE_COMMAND}" -E copy_if_different
      "${_aitutor_sodium_source}/builds/msvc/version.h"
      "${_aitutor_sodium_include}/sodium/version.h"
    BUILD_BYPRODUCTS "${_aitutor_sodium_library}"
  )

  add_library(aitutor_sodium STATIC IMPORTED GLOBAL)
  set_target_properties(aitutor_sodium PROPERTIES
    IMPORTED_LOCATION "${_aitutor_sodium_library}"
    INTERFACE_INCLUDE_DIRECTORIES "${_aitutor_sodium_include}"
    INTERFACE_COMPILE_DEFINITIONS SODIUM_STATIC
  )
  set(AITUTOR_SODIUM_TARGET aitutor_sodium)
else()
  find_package(PkgConfig REQUIRED)
  pkg_check_modules(SODIUM REQUIRED IMPORTED_TARGET libsodium)
  set(AITUTOR_SODIUM_TARGET PkgConfig::SODIUM)
  find_package(nlohmann_json CONFIG REQUIRED)
endif()

function(add_auth_library target is_test)
  add_library(${target} STATIC aitutor_release_auth.cpp)
  target_include_directories(${target} PUBLIC ${CMAKE_CURRENT_SOURCE_DIR})
  target_link_libraries(${target} PUBLIC ${AITUTOR_SODIUM_TARGET} nlohmann_json::nlohmann_json)
  if(is_test)
    target_compile_definitions(${target} PRIVATE AITUTOR_TEST_BUILD=1)
  endif()
  if(MSVC)
    target_compile_options(${target} PRIVATE /W4 /permissive-)
  else()
    target_compile_options(${target} PRIVATE -Wall -Wextra)
  endif()
endfunction()

add_auth_library(aitutor_release_auth FALSE)
add_auth_library(aitutor_release_auth_test TRUE)
if(NOT AITUTOR_RELEASE_KEY_ID STREQUAL "")
  target_compile_definitions(aitutor_release_auth PRIVATE
    AITUTOR_RELEASE_TRUST_CONFIGURED=1
    AITUTOR_RELEASE_KEY_ID=\"${AITUTOR_RELEASE_KEY_ID}\"
    AITUTOR_RELEASE_PUBLIC_KEY_HEX=\"${AITUTOR_RELEASE_PUBLIC_KEY_HEX}\"
  )
endif()

if(WIN32)
  add_dependencies(aitutor_release_auth aitutor_libsodium_external)
  add_dependencies(aitutor_release_auth_test aitutor_libsodium_external)
  add_executable(aitutor_supervisor ../windows/aitutor_supervisor.cpp)
  target_compile_definitions(aitutor_supervisor PRIVATE NOMINMAX)
  target_link_libraries(aitutor_supervisor PRIVATE aitutor_release_auth shell32 winhttp)
  add_executable(aitutor_supervisor_tests ../windows/aitutor_supervisor.cpp)
  target_compile_definitions(aitutor_supervisor_tests PRIVATE NOMINMAX)
  target_compile_definitions(aitutor_supervisor_tests PRIVATE AITUTOR_SUPERVISOR_TEST_BUILD=1)
  target_link_libraries(aitutor_supervisor_tests PRIVATE aitutor_release_auth_test shell32 winhttp)
  add_executable(aitutor_overlapped_pipe_tests ../windows/overlapped_pipe_tests.cpp)
  add_dependencies(aitutor_supervisor_tests aitutor_overlapped_pipe_tests)
endif()
