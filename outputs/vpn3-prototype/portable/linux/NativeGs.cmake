function(vpn3_add_native_gs target kzgs pcsx2)
    find_package(X11 REQUIRED)
    find_package(PNG REQUIRED)
    find_package(JPEG REQUIRED)
    find_package(PkgConfig REQUIRED)
    pkg_check_modules(gs_dbus REQUIRED IMPORTED_TARGET dbus-1)
    find_path(gs_webp_include webp/decode.h REQUIRED)
    find_path(gs_zstd_include zstd.h REQUIRED)
    find_library(gs_webp_library webp REQUIRED)
    find_library(gs_zstd_library zstd REQUIRED)

    set(common "${pcsx2}/common")
    set(core "${pcsx2}/pcsx2")
    set(third_party "${pcsx2}/3rdparty")
    set(gs "${core}/GS")
    set(gl "${gs}/Renderers/OpenGL")
    file(GLOB lzma CONFIGURE_DEPENDS "${third_party}/lzma/src/*.c")
    set(gs_sources
        GS.cpp GSClut.cpp GSDrawingContext.cpp GSDrawingEnvironment.cpp GSDump.cpp
        GSLocalMemory.cpp GSLzma.cpp GSPerfMon.cpp GSPng.cpp GSRingHeap.cpp
        GSState.cpp GSTables.cpp GSUtil.cpp GSVector.cpp GSBlock.cpp GSLocalMemoryMultiISA.cpp GSXXH.cpp
        Renderers/Common/GSDevice.cpp Renderers/Common/GSDirtyRect.cpp Renderers/Common/GSFunctionMap.cpp
        Renderers/Common/GSRenderer.cpp Renderers/Common/GSTexture.cpp Renderers/Common/GSVertexTrace.cpp
        Renderers/Common/GSVertexTraceFMM.cpp Renderers/Null/GSRendererNull.cpp
        Renderers/HW/GSHwHack.cpp Renderers/HW/GSRendererHW.cpp Renderers/HW/GSRendererHWMultiISA.cpp
        Renderers/HW/GSTextureCache.cpp Renderers/HW/GSTextureReplacementLoaders.cpp Renderers/HW/GSTextureReplacements.cpp
        Renderers/SW/GSTextureCacheSW.cpp Renderers/SW/GSDrawScanline.cpp Renderers/SW/GSRasterizer.cpp
        Renderers/SW/GSRendererSW.cpp Renderers/SW/GSDrawScanlineCodeGenerator.all.cpp
        Renderers/SW/GSSetupPrimCodeGenerator.all.cpp
    )
    list(TRANSFORM gs_sources PREPEND "${gs}/")
    set(common_sources
        AlignedMalloc.cpp Assertions.cpp Console.cpp DynamicLibrary.cpp Error.cpp FastJmp.cpp
        FileSystem.cpp HostSys.cpp Image.cpp MD5Digest.cpp MemorySettingsInterface.cpp Perf.cpp
        ProgressCallback.cpp ReadbackSpinManager.cpp Semaphore.cpp SettingsWrapper.cpp SmallString.cpp
        StringUtil.cpp TextureDecompress.cpp Timer.cpp WindowInfo.cpp
        Linux/LnxHostSys.cpp Linux/LnxThreads.cpp Linux/LnxMisc.cpp
    )
    list(TRANSFORM common_sources PREPEND "${common}/")
    set(linux "${CMAKE_CURRENT_FUNCTION_LIST_DIR}")

    # Keep PCSX2's GL loader and C++ support symbols private to this library.
    # The host uses Raylib's GL loader and the separate microVU library.
    add_library(${target} SHARED
        "${kzgs}/src/kzgs.cpp" "${kzgs}/src/kz_inspect.cpp" "${kzgs}/shim/HostShim.cpp"
        "${kzgs}/shim/EmuShims.cpp" "${kzgs}/shim/ImGuiShim.cpp"
        "${linux}/LinuxGsShims.cpp"
        "${core}/Pcsx2Config.cpp" "${core}/SourceLog.cpp"
        "${gl}/GLContext.cpp" "${gl}/GLContextEGL.cpp" "${gl}/GLContextEGLX11.cpp"
        "${gl}/GLProgram.cpp" "${gl}/GLShaderCache.cpp" "${gl}/GLState.cpp"
        "${gl}/GLStreamBuffer.cpp" "${gl}/GSDeviceOGL.cpp" "${gl}/GSTextureOGL.cpp"
        "${third_party}/glad/src/gl.c" "${third_party}/glad/src/egl.c"
        "${third_party}/fmt/src/format.cc" "${third_party}/fmt/src/os.cc"
        "${third_party}/imgui/src/imgui.cpp" "${third_party}/imgui/src/imgui_draw.cpp"
        "${third_party}/imgui/src/imgui_tables.cpp" "${third_party}/imgui/src/imgui_widgets.cpp"
        "${third_party}/imgui/src/imgui_stdlib.cpp" "${third_party}/simpleini/src/ConvertUTF.c"
        ${lzma} ${gs_sources} ${common_sources}
    )
    target_compile_features(${target} PRIVATE cxx_std_20)
    target_compile_options(${target} PRIVATE -mavx2 -Wno-attributes -fno-semantic-interposition
        "$<$<COMPILE_LANGUAGE:CXX>:-include;${core}/PrecompiledHeader.h>")
    target_compile_definitions(${target} PRIVATE
        _M_X86=1 ENABLE_OPENGL X11_API XBYAK_NO_EXCEPTION _7ZIP_ST Z7_ST IMGUI_USER_CONFIG="kzgs_imconfig.h"
    )
    target_include_directories(${target}
        PUBLIC "${kzgs}/include"
        PRIVATE "${kzgs}/shim/include" "${pcsx2}" "${core}" "${third_party}/include"
            "${third_party}/fmt/include" "${third_party}/fast_float/include" "${third_party}/glad/include"
            "${third_party}/imgui/include" "${third_party}/lzma/include"
            "${third_party}/simpleini/include" "${third_party}/xbyak"
            "${gs_webp_include}" "${gs_zstd_include}"
    )
    target_link_libraries(${target} PRIVATE PNG::PNG JPEG::JPEG X11::X11 X11::Xrandr X11::Xi
        PkgConfig::gs_dbus cpuinfo "${gs_webp_library}" "${gs_zstd_library}" ${CMAKE_DL_LIBS})
    target_link_options(${target} PRIVATE
        "LINKER:--version-script,${linux}/NativeGs.exports" "LINKER:--no-undefined")
    set_target_properties(${target} PROPERTIES LINK_DEPENDS "${linux}/NativeGs.exports")
endfunction()
