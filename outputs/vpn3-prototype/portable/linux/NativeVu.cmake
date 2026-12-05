function(vpn3_add_native_vu target kzvu pcsx2)
    set(common "${pcsx2}/common")
    set(core "${pcsx2}/pcsx2")
    set(third_party "${pcsx2}/3rdparty")
    add_library(${target} STATIC
        "${kzvu}/src/kzvu.cpp"
        "${kzvu}/shim/KzvuEeRecStubs.cpp"
        "${kzvu}/shim/KzvuShims.cpp"
        "${kzvu}/shim/unity/KzvuMicroVU.cpp"
        "${core}/VUops.cpp"
        "${core}/VUflags.cpp"
        "${core}/VU1microInterp.cpp"
        "${core}/VU0microInterp.cpp"
        "${common}/AlignedMalloc.cpp"
        "${common}/Assertions.cpp"
        "${common}/Console.cpp"
        "${common}/Error.cpp"
        "${common}/FileSystem.cpp"
        "${common}/Perf.cpp"
        "${common}/StringUtil.cpp"
        "${common}/SmallString.cpp"
        "${common}/Timer.cpp"
        "${common}/emitter/bmi.cpp"
        "${common}/emitter/fpu.cpp"
        "${common}/emitter/groups.cpp"
        "${common}/emitter/jmp.cpp"
        "${common}/emitter/legacy.cpp"
        "${common}/emitter/legacy_sse.cpp"
        "${common}/emitter/movs.cpp"
        "${common}/emitter/simd.cpp"
        "${common}/emitter/x86emitter.cpp"
        "${third_party}/fmt/src/format.cc"
    )
    target_compile_features(${target} PRIVATE cxx_std_20)
    target_compile_definitions(${target} PRIVATE _M_X86=1)
    target_compile_options(${target} PRIVATE -mavx2 -mxsave -Wno-attributes -include "${kzvu}/shim/include/kzvu_rename.h")
    set_source_files_properties(
        "${core}/VUops.cpp" "${core}/VUflags.cpp"
        "${core}/VU1microInterp.cpp" "${core}/VU0microInterp.cpp"
        "${kzvu}/src/kzvu.cpp"
        PROPERTIES COMPILE_OPTIONS "-include;${kzvu}/shim/include/kzvu_prefix.h"
    )
    target_include_directories(${target}
        PUBLIC "${kzvu}/include"
        PRIVATE "${kzvu}/shim/include" "${pcsx2}" "${core}"
                "${third_party}/fmt/include" "${third_party}/fast_float/include"
    )
endfunction()
