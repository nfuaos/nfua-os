cmake_minimum_required(VERSION 3.16)

project(linux-gamecapture
    LANGUAGES C
    VERSION 1.0.0)

include(GNUInstallDirs)
find_package(PkgConfig REQUIRED)
find_package(Threads REQUIRED)

pkg_check_modules(VULKAN vulkan)
pkg_check_modules(X11 x11 IMPORTED_TARGET)
pkg_check_modules(XCB xcb IMPORTED_TARGET)
pkg_check_modules(XCB_XFIXES xcb-xfixes IMPORTED_TARGET)
pkg_check_modules(XRANDR xrandr IMPORTED_TARGET)

option(BUILD_PLUGIN "Build OBS Studio plugin" ON)

if(CMAKE_SIZEOF_VOID_P EQUAL 4)
    set(LAYER_SUFFIX "_32")
else()
    set(LAYER_SUFFIX "_64")
endif()

if(VULKAN_VERSION)
    set(LAYER_API_VERSION "${VULKAN_VERSION}")
else()
    set(LAYER_API_VERSION "1.4.341")
endif()

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
add_compile_options(-Wall -Wextra -Wno-unused-parameter)

set(LAYER_LIBRARY_PATH "${CMAKE_INSTALL_FULL_LIBDIR}/libVkLayer_gamecapture.so")
configure_file(
    "${CMAKE_CURRENT_SOURCE_DIR}/src/gamecapture_layer.json.in"
    "${CMAKE_CURRENT_BINARY_DIR}/gamecapture${LAYER_SUFFIX}.json"
    @ONLY
)

add_library(VkLayer_gamecapture MODULE
    src/vklayer.c
    src/ipc_client.c
    src/proc_info.c
)
set_target_properties(VkLayer_gamecapture PROPERTIES
    LINK_FLAGS "-Wl,--version-script=\"${CMAKE_CURRENT_SOURCE_DIR}/src/vklayer.version\""
)
target_compile_definitions(VkLayer_gamecapture PRIVATE
    GC_VERSION="${PROJECT_VERSION}"
)
target_include_directories(VkLayer_gamecapture PRIVATE
    "${CMAKE_CURRENT_SOURCE_DIR}/src"
    "${CMAKE_CURRENT_BINARY_DIR}"
)
if(VULKAN_INCLUDE_DIRS)
    target_include_directories(VkLayer_gamecapture PRIVATE ${VULKAN_INCLUDE_DIRS})
endif()
if(X11_FOUND)
    target_compile_definitions(VkLayer_gamecapture PRIVATE HAVE_X11_XLIB=1)
    target_include_directories(VkLayer_gamecapture PRIVATE ${X11_INCLUDE_DIRS})
endif()
if(XCB_FOUND)
    target_compile_definitions(VkLayer_gamecapture PRIVATE HAVE_X11_XCB=1)
    target_include_directories(VkLayer_gamecapture PRIVATE ${XCB_INCLUDE_DIRS})
endif()
target_link_libraries(VkLayer_gamecapture PRIVATE Threads::Threads)

install(TARGETS VkLayer_gamecapture
    LIBRARY DESTINATION "${CMAKE_INSTALL_FULL_LIBDIR}"
)
install(FILES "${CMAKE_CURRENT_BINARY_DIR}/gamecapture${LAYER_SUFFIX}.json"
    DESTINATION "${CMAKE_INSTALL_FULL_DATAROOTDIR}/vulkan/implicit_layer.d"
)

if(BUILD_PLUGIN)
    pkg_check_modules(LIBOBS libobs REQUIRED)
    pkg_check_modules(EGL egl IMPORTED_TARGET REQUIRED)
    if(NOT X11_FOUND OR NOT XCB_FOUND OR NOT XCB_XFIXES_FOUND OR NOT XRANDR_FOUND)
        message(FATAL_ERROR "X11, XCB, XCB-XFixes, and XRandR development libraries are required to build the OBS plugin")
    endif()

    add_library(linux-gamecapture MODULE
        src/plugin.c
        src/x11_watch.c
        src/xcursor.c
        src/proc_info.c
    )
    set_target_properties(linux-gamecapture PROPERTIES PREFIX "")
    target_compile_definitions(linux-gamecapture PRIVATE
        GC_VERSION="${PROJECT_VERSION}"
        GC_PLUGIN_NAME="linux-gamecapture"
    )
    target_include_directories(linux-gamecapture PRIVATE
        "${CMAKE_CURRENT_SOURCE_DIR}/src"
        "${CMAKE_CURRENT_BINARY_DIR}"
        ${LIBOBS_INCLUDE_DIRS}
        "/usr/include/obs"
    )
    # Compile against OBS headers without adding libobs to DT_NEEDED so the
    # package stays decoupled from obs-studio and resolves libobs symbols from
    # the host OBS process when loaded.
    target_compile_options(linux-gamecapture PRIVATE
        ${LIBOBS_CFLAGS_OTHER}
    )
    target_link_libraries(linux-gamecapture PRIVATE
        PkgConfig::EGL
        PkgConfig::X11
        PkgConfig::XCB
        PkgConfig::XCB_XFIXES
        PkgConfig::XRANDR
        Threads::Threads
    )

    install(TARGETS linux-gamecapture
        LIBRARY DESTINATION "${CMAKE_INSTALL_FULL_LIBDIR}/obs-plugins"
    )
    file(GLOB locale_files "${CMAKE_CURRENT_SOURCE_DIR}/data/locale/*.ini")
    install(FILES ${locale_files}
        DESTINATION "${CMAKE_INSTALL_FULL_DATAROOTDIR}/obs/obs-plugins/linux-gamecapture/locale"
    )
endif()
