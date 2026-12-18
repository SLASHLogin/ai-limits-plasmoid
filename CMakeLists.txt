cmake_minimum_required(VERSION 3.16)
<<<<<<< HEAD
project(limit-widget VERSION 1.5.1 LANGUAGES NONE)
=======
project(limit-widget VERSION 1.6.0 LANGUAGES NONE)
>>>>>>> aa6ac06 (Isolate collector tests and check provider modules in CI)

include(CTest)

set(CMAKE_INSTALL_BINDIR "bin" CACHE PATH "User executables directory")
set(CMAKE_INSTALL_DATADIR "share" CACHE PATH "Shared data directory")
set(PLASMA_APPLETS_INSTALL_DIR "${CMAKE_INSTALL_DATADIR}/plasma/plasmoids"
    CACHE PATH "Directory in which Plasma applets are installed")

install(DIRECTORY package/
    DESTINATION "${PLASMA_APPLETS_INSTALL_DIR}/dev.slashlogin.ailimits"
    PATTERN "*.qmlc" EXCLUDE
    PATTERN "__pycache__" EXCLUDE)
install(PROGRAMS
    package/contents/tools/limit-widget-helper
    helper/limit-widget-claude-statusline
    helper/limit-widget-setup
    DESTINATION "${CMAKE_INSTALL_BINDIR}")

if(BUILD_TESTING)
    find_package(Python3 COMPONENTS Interpreter REQUIRED)
    # The whole suite, with outbound network access blocked: the collector,
    # vendor fixtures, and every provider module.
    add_test(
        NAME offline
        COMMAND "${CMAKE_CURRENT_SOURCE_DIR}/tests/run-offline.sh"
    )
endif()

add_custom_target(check-qml
    COMMAND ${CMAKE_COMMAND} -E echo "Run qmllint with the Qt/KDE import path from your Plasma installation."
    VERBATIM
)
