cmake_minimum_required(VERSION 3.16)
project(depotready VERSION 0.1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

add_library(depotready STATIC src/planner.cpp)
target_include_directories(depotready PUBLIC
    $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>)
target_compile_options(depotready PRIVATE -Wall -Wextra -Wpedantic -Werror)

enable_testing()

find_package(GTest QUIET)
if(NOT GTest_FOUND)
    include(FetchContent)
    FetchContent_Declare(
        googletest
        URL https://github.com/google/googletest/archive/refs/tags/v1.15.2.tar.gz
        DOWNLOAD_EXTRACT_TIMESTAMP TRUE
    )
    set(INSTALL_GTEST OFF CACHE BOOL "" FORCE)
    set(gtest_force_shared_crt ON CACHE BOOL "" FORCE)
    FetchContent_MakeAvailable(googletest)
endif()

add_executable(depotready_tests tests/planner_test.cpp)
target_link_libraries(depotready_tests PRIVATE depotready GTest::gtest_main)
target_compile_options(depotready_tests PRIVATE -Wall -Wextra -Wpedantic -Werror)
# GCC 16 at -O3 reports a false -Wnonnull inside std::vector::assign for a
# trivial struct (LimitStep). The warning is in libstdc++, not this test.
if(CMAKE_CXX_COMPILER_ID STREQUAL "GNU" AND CMAKE_CXX_COMPILER_VERSION VERSION_GREATER_EQUAL 16)
    target_compile_options(depotready_tests PRIVATE -Wno-nonnull)
endif()

include(GoogleTest)
gtest_discover_tests(depotready_tests DISCOVERY_TIMEOUT 30)
