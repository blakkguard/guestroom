cmake_minimum_required(VERSION 3.22)
project(GuestroomViewer VERSION 1.1.4 LANGUAGES CXX)

include(GNUInstallDirs)
set(CMAKE_RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}")

option(GUESTROOM_VIEWER_SMOKE_TESTS "Run tests against disposable diskless QEMU guests" OFF)
if(GUESTROOM_VIEWER_SMOKE_TESTS)
    enable_testing()
endif()

set(VIRTUAL_VIEWER_QT_GUESTROOM ON)
set(VIRTUAL_VIEWER_QT_VERSION "${PROJECT_VERSION}")
add_subdirectory(viewer)

install(FILES packaging/guestroom-viewer.desktop DESTINATION ${CMAKE_INSTALL_DATADIR}/applications)
install(FILES guestroom/guestroom.svg DESTINATION ${CMAKE_INSTALL_DATADIR}/icons/hicolor/scalable/apps)
