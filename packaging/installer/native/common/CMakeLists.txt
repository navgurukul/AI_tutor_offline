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

  # ReleaseLIB is a static archive, but upstream currently selects /MT for it.
  # The supervisor targets use CMake's /MD default. Add an x64-only override to
  # the pinned project after its property sheets; do not change the shared
  # ReleaseLIB.props used by other architectures. The generated script checks
  # the upstream structure and is idempotent across CMake reconfigure.
  set(_aitutor_sodium_crt_override_script
    "${CMAKE_CURRENT_BINARY_DIR}/aitutor_set_libsodium_dynamic_crt.cmake")
  file(WRITE "${_aitutor_sodium_crt_override_script}" [=[
if(NOT DEFINED AITUTOR_SODIUM_SOURCE OR NOT IS_DIRECTORY "${AITUTOR_SODIUM_SOURCE}")
  message(FATAL_ERROR "Pinned libsodium source directory is unavailable for CRT validation")
endif()
string(LENGTH "${AITUTOR_SODIUM_CRT_OVERRIDE_SCRIPT_SHA256}" _script_hash_length)
if(NOT DEFINED AITUTOR_SODIUM_CRT_OVERRIDE_SCRIPT_SHA256 OR NOT _script_hash_length EQUAL 64 OR
   NOT AITUTOR_SODIUM_CRT_OVERRIDE_SCRIPT_SHA256 MATCHES "^[0-9a-f]+$")
  message(FATAL_ERROR "Pinned libsodium CRT override script identity is missing or malformed")
endif()

set(_project "${AITUTOR_SODIUM_SOURCE}/builds/msvc/vs2022/libsodium/libsodium.vcxproj")
set(_release_props "${AITUTOR_SODIUM_SOURCE}/builds/msvc/properties/ReleaseLIB.props")
set(_output_props "${AITUTOR_SODIUM_SOURCE}/builds/msvc/properties/Output.props")
set(_library_props "${AITUTOR_SODIUM_SOURCE}/builds/msvc/properties/LIB.props")
set(_project_props "${AITUTOR_SODIUM_SOURCE}/builds/msvc/vs2022/libsodium/libsodium.props")
foreach(_file IN ITEMS "${_project}" "${_release_props}" "${_output_props}" "${_library_props}" "${_project_props}")
  if(NOT EXISTS "${_file}")
    message(FATAL_ERROR "Pinned libsodium MSBuild structure changed; missing ${_file}")
  endif()
endforeach()

file(READ "${_project}" _project_text)
foreach(_expected IN ITEMS
    "ProjectConfiguration Include=\"ReleaseLIB|x64\""
    "$(Configuration).props"
    "ConfigurationType Condition=\"$(Configuration.IndexOf('DLL')) == -1\">StaticLibrary</ConfigurationType>")
  string(FIND "${_project_text}" "${_expected}" _found)
  if(_found EQUAL -1)
    message(FATAL_ERROR "Pinned libsodium project no longer matches the expected static ReleaseLIB|x64 layout")
  endif()
endforeach()

# These sheets are imported after ReleaseLIB.props. Fail if an upstream change
# adds another CRT override after the x64-only group inserted below.
foreach(_later_props IN ITEMS "${_output_props}" "${_project_props}")
  file(READ "${_later_props}" _later_props_text)
  string(FIND "${_later_props_text}" "<RuntimeLibrary>" _runtime_override)
  if(NOT _runtime_override EQUAL -1)
    message(FATAL_ERROR "Pinned libsodium has a later RuntimeLibrary override in ${_later_props}")
  endif()
endforeach()

file(READ "${_library_props}" _library_props_text)
string(FIND "${_library_props_text}" "<TargetExt>.lib</TargetExt>" _static_archive_marker)
if(_static_archive_marker EQUAL -1)
  message(FATAL_ERROR "Pinned libsodium ReleaseLIB no longer produces a static .lib archive")
endif()

file(READ "${_release_props}" _release_props_text)
set(_upstream_static_crt "<RuntimeLibrary>MultiThreaded</RuntimeLibrary>")
string(REGEX MATCHALL "${_upstream_static_crt}" _upstream_static_matches "${_release_props_text}")
string(REGEX MATCHALL "<RuntimeLibrary>[^<]+</RuntimeLibrary>" _release_runtime_entries "${_release_props_text}")
list(LENGTH _upstream_static_matches _upstream_static_count)
list(LENGTH _release_runtime_entries _release_runtime_count)
if(NOT (_upstream_static_count EQUAL 1 AND _release_runtime_count EQUAL 1))
  message(FATAL_ERROR "Pinned libsodium ReleaseLIB.props no longer has its expected /MT default")
endif()

set(_runtime_entries "<RuntimeLibrary>MultiThreadedDLL</RuntimeLibrary>")
set(_x64_condition "Condition=\"'$(Configuration)|$(Platform)' == 'ReleaseLIB|x64'\"")
set(_x64_override "  <ItemDefinitionGroup ${_x64_condition}>\n    <ClCompile>\n      ${_runtime_entries}\n    </ClCompile>\n  </ItemDefinitionGroup>")
string(REGEX MATCHALL "<RuntimeLibrary>[^<]+</RuntimeLibrary>" _project_runtime_entries "${_project_text}")
list(LENGTH _project_runtime_entries _project_runtime_count)
string(FIND "${_project_text}" "${_x64_condition}" _condition_position)
string(FIND "${_project_text}" "${_runtime_entries}" _runtime_position)
if(_project_runtime_count EQUAL 0)
  string(REGEX MATCHALL "</ImportGroup>[ \t\r\n]*<ItemGroup>" _insertion_anchors "${_project_text}")
  list(LENGTH _insertion_anchors _anchor_count)
  if(NOT _anchor_count EQUAL 1)
    message(FATAL_ERROR "Pinned libsodium project no longer has one property-sheet insertion point")
  endif()
  string(REGEX REPLACE "</ImportGroup>([ \t\r\n]*)<ItemGroup>"
    "</ImportGroup>\n${_x64_override}\n  <ItemGroup>" _project_text "${_project_text}")
  file(WRITE "${_project}" "${_project_text}")
elseif(NOT (_project_runtime_count EQUAL 1 AND NOT _condition_position EQUAL -1 AND
            NOT _runtime_position EQUAL -1))
  message(FATAL_ERROR "Pinned libsodium project has an unexpected RuntimeLibrary override")
endif()

file(READ "${_project}" _verified_project_text)
string(REGEX MATCHALL "<RuntimeLibrary>[^<]+</RuntimeLibrary>" _verified_runtime_entries "${_verified_project_text}")
list(LENGTH _verified_runtime_entries _verified_runtime_count)
string(FIND "${_verified_project_text}" "${_x64_condition}" _verified_condition_position)
string(FIND "${_verified_project_text}" "${_runtime_entries}" _verified_runtime_position)
string(FIND "${_verified_project_text}" "</ImportGroup>" _property_sheets_end)
string(FIND "${_verified_project_text}" "<ItemGroup>" _first_item_group)
if(NOT (_verified_runtime_count EQUAL 1 AND NOT _verified_condition_position EQUAL -1 AND
        NOT _verified_runtime_position EQUAL -1 AND _property_sheets_end LESS _verified_condition_position AND
        _verified_condition_position LESS _first_item_group))
  message(FATAL_ERROR "Could not establish the x64-only MultiThreadedDLL (/MD) override")
endif()
message(STATUS "Pinned libsodium ReleaseLIB|x64 uses MultiThreadedDLL (/MD); other architectures and static output are unchanged")
]=])
file(SHA256 "${_aitutor_sodium_crt_override_script}" _aitutor_sodium_crt_override_script_sha256)

  # libsodium has no upstream CMake build. Use its pinned MSVC project while
  # CMake manages acquisition and build ordering. CMake extracts the pinned
  # .tar.gz; no 7-Zip tool is involved.
  ExternalProject_Add(aitutor_libsodium_external
    PREFIX "${_aitutor_sodium_ep_prefix}"
    URL https://github.com/jedisct1/libsodium/archive/refs/tags/1.0.23-RELEASE.tar.gz
    URL_HASH SHA512=9e4c3eba7145118aebcc776a3c6ed6292b8fb65d0ac5f3bd07d15886d3f817af5b35ba57e54b75bc1231a509a41fa5042ca78ae417ce850d1bb118b6a9fe68b6
    SOURCE_DIR "${_aitutor_sodium_source}"
    PATCH_COMMAND
      "${CMAKE_COMMAND}"
      "-DAITUTOR_SODIUM_SOURCE=${_aitutor_sodium_source}"
      "-DAITUTOR_SODIUM_CRT_OVERRIDE_SCRIPT_SHA256=${_aitutor_sodium_crt_override_script_sha256}"
      -P "${_aitutor_sodium_crt_override_script}"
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
  if(MSVC)
    target_compile_options(aitutor_supervisor_tests PRIVATE /Zi)
    target_link_options(aitutor_supervisor_tests PRIVATE /DEBUG)
  endif()
  target_link_libraries(aitutor_supervisor_tests PRIVATE aitutor_release_auth_test shell32 winhttp)
  add_executable(aitutor_overlapped_pipe_tests ../windows/overlapped_pipe_tests.cpp)
  add_dependencies(aitutor_supervisor_tests aitutor_overlapped_pipe_tests)
endif()
