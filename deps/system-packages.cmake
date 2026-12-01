include_guard(GLOBAL)

# Probe in a separate project: package configs can call find_dependency(REQUIRED),
# and a broken installation must fall back to a source build without aborting us.
# Keep ENABLE_* untouched so switching preference or groups re-evaluates selection.
function(gr_deps_include name enabled)
  if(NOT enabled)
    return()
  endif()

  if(GR_DEPS_PREFER_SYSTEM_PACKAGES)
    set(probe_dir "${CMAKE_BINARY_DIR}/system-packages/${name}")
    file(MAKE_DIRECTORY "${probe_dir}")
    # Do not retain cached package paths after a package is removed or upgraded.
    file(REMOVE "${probe_dir}/CMakeCache.txt")
    file(REMOVE_RECURSE "${probe_dir}/CMakeFiles")
    set(probe_args "")
    if(CMAKE_GENERATOR_PLATFORM)
      list(APPEND probe_args -A "${CMAKE_GENERATOR_PLATFORM}")
    endif()
    if(CMAKE_GENERATOR_TOOLSET)
      list(APPEND probe_args -T "${CMAKE_GENERATOR_TOOLSET}")
    endif()
    foreach(variable CMAKE_C_COMPILER CMAKE_CXX_COMPILER CMAKE_TOOLCHAIN_FILE
                     CMAKE_SYSROOT CMAKE_FIND_ROOT_PATH CMAKE_OSX_SYSROOT
                     CMAKE_OSX_ARCHITECTURES CMAKE_OSX_DEPLOYMENT_TARGET)
      if(DEFINED ${variable} AND NOT "${${variable}}" STREQUAL "")
        string(REPLACE ";" "\\;" value "${${variable}}")
        list(APPEND probe_args "-D${variable}:STRING=${value}")
      endif()
    endforeach()
    execute_process(
      COMMAND "${CMAKE_COMMAND}"
              -S "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/package-probe"
              -B "${probe_dir}" -G "${CMAKE_GENERATOR}"
              ${probe_args} ${GR_DEPS_EXTRA_CMAKE_ARGS}
              "-DGR_DEPS_PACKAGE:STRING=${name}"
              "-DCMAKE_PREFIX_PATH:STRING=${GR_DEPS_PREFIX_PATH}"
      RESULT_VARIABLE result OUTPUT_VARIABLE output ERROR_VARIABLE error)
    file(WRITE "${probe_dir}/configure.log" "${output}${error}")
    if("${result}" STREQUAL "0")
      message(STATUS "gr-deps ${name}: using installed package")
      # Preserve dependency edges, e.g. cppzmq -> libzmq, without building anything.
      add_custom_target(${name})
      return()
    endif()
  endif()

  message(STATUS "gr-deps ${name}: building pinned source")
  include(${name})
endfunction()
