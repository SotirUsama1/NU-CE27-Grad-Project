cmake_minimum_required(VERSION 3.8)
project(warehouse_gui_fps)

find_package(ament_cmake REQUIRED)
find_package(gazebo REQUIRED)
find_package(Qt5Widgets REQUIRED)

set(CMAKE_AUTOMOC ON)

add_library(warehouse_gui_fps SHARED
  src/SetRenderRatePlugin.cc
)

target_include_directories(warehouse_gui_fps PUBLIC
  ${GAZEBO_INCLUDE_DIRS}
)

target_link_directories(warehouse_gui_fps PUBLIC
  ${GAZEBO_LIBRARY_DIRS}
)

target_link_libraries(warehouse_gui_fps
  ${GAZEBO_LIBRARIES}
  gazebo_gui
  Qt5::Widgets
)

install(TARGETS warehouse_gui_fps
  LIBRARY DESTINATION lib
)

ament_package()
