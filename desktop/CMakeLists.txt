cmake_minimum_required(VERSION 3.20)
project(type-assist-tray LANGUAGES CXX)

include(GNUInstallDirs)
find_package(Qt6 REQUIRED COMPONENTS Widgets Network DBus)
find_package(KF6DBusAddons REQUIRED)
find_package(KF6StatusNotifierItem REQUIRED)
find_package(KF6WindowSystem REQUIRED)

add_executable(type-assist-tray main.cpp statuswindow.cpp installationpage.cpp settingspage.cpp
    settingscard.cpp dictationtest.cpp editorfocus.cpp)
target_compile_features(type-assist-tray PRIVATE cxx_std_17)
target_link_libraries(type-assist-tray PRIVATE
    Qt6::Widgets Qt6::Network Qt6::DBus
    KF6::DBusAddons KF6::StatusNotifierItem KF6::WindowSystem)
install(TARGETS type-assist-tray RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR})
