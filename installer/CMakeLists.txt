cmake_minimum_required(VERSION 3.20)
project(type-assist-setup LANGUAGES CXX)

find_package(Qt6 REQUIRED COMPONENTS Widgets)
add_executable(type-assist-setup main.cpp)
target_compile_features(type-assist-setup PRIVATE cxx_std_17)
target_link_libraries(type-assist-setup PRIVATE Qt6::Widgets)
