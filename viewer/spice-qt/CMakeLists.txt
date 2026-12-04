cmake_minimum_required(VERSION 3.22)
project(SpiceQt VERSION 0.1.0 LANGUAGES C CXX)

include(GNUInstallDirs)
find_package(Qt6 REQUIRED COMPONENTS Widgets GuiPrivate)
find_package(PkgConfig REQUIRED)
pkg_check_modules(Spice REQUIRED IMPORTED_TARGET spice-client-glib-2.0>=0.35)

pkg_check_modules(Wayland REQUIRED IMPORTED_TARGET wayland-client)
pkg_get_variable(WaylandProtocols wayland-protocols pkgdatadir)
find_program(WaylandScanner wayland-scanner REQUIRED)
set(protocol "${WaylandProtocols}/unstable/keyboard-shortcuts-inhibit/keyboard-shortcuts-inhibit-unstable-v1.xml")
set(protocol_header "${CMAKE_CURRENT_BINARY_DIR}/keyboard-shortcuts-inhibit-client.h")
set(protocol_code "${CMAKE_CURRENT_BINARY_DIR}/keyboard-shortcuts-inhibit.c")
add_custom_command(OUTPUT "${protocol_header}" "${protocol_code}"
    COMMAND "${WaylandScanner}" client-header "${protocol}" "${protocol_header}"
    COMMAND "${WaylandScanner}" private-code "${protocol}" "${protocol_code}"
    DEPENDS "${protocol}" VERBATIM)

add_library(spice-qt STATIC backend.h console.cpp spicebackend.cpp shortcutinhibitor.cpp
    "${protocol_header}" "${protocol_code}")
target_include_directories(spice-qt PRIVATE "${CMAKE_CURRENT_BINARY_DIR}")
set_target_properties(spice-qt PROPERTIES AUTOMOC ON POSITION_INDEPENDENT_CODE ON)
target_compile_features(spice-qt PUBLIC cxx_std_17)
add_library(SpiceQt::spice-qt ALIAS spice-qt)
target_include_directories(spice-qt PUBLIC $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}>
    $<INSTALL_INTERFACE:${CMAKE_INSTALL_INCLUDEDIR}/spice-qt>)
target_link_libraries(spice-qt PUBLIC Qt6::Widgets PRIVATE PkgConfig::Spice PkgConfig::Wayland Qt6::GuiPrivate)

if(PROJECT_IS_TOP_LEVEL)
    include(CMakePackageConfigHelpers)
    set(package_dir "${CMAKE_INSTALL_LIBDIR}/cmake/SpiceQt")
    configure_package_config_file(SpiceQtConfig.cmake.in
        "${CMAKE_CURRENT_BINARY_DIR}/SpiceQtConfig.cmake" INSTALL_DESTINATION "${package_dir}")
    write_basic_package_version_file("${CMAKE_CURRENT_BINARY_DIR}/SpiceQtConfigVersion.cmake"
        COMPATIBILITY SameMajorVersion)
    install(TARGETS spice-qt EXPORT SpiceQtTargets ARCHIVE DESTINATION "${CMAKE_INSTALL_LIBDIR}")
    install(FILES backend.h console.h spicebackend.h shortcutinhibitor.h DESTINATION "${CMAKE_INSTALL_INCLUDEDIR}/spice-qt")
    install(EXPORT SpiceQtTargets NAMESPACE SpiceQt:: DESTINATION "${package_dir}")
    install(FILES "${CMAKE_CURRENT_BINARY_DIR}/SpiceQtConfig.cmake"
        "${CMAKE_CURRENT_BINARY_DIR}/SpiceQtConfigVersion.cmake" DESTINATION "${package_dir}")
endif()
