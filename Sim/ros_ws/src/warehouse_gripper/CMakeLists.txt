cmake_minimum_required(VERSION 3.8)
project(warehouse_gripper)

find_package(ament_cmake REQUIRED)
find_package(gazebo_dev REQUIRED)
find_package(gazebo_ros REQUIRED)
find_package(rclcpp REQUIRED)
find_package(std_msgs REQUIRED)
find_package(std_srvs REQUIRED)

# Gazebo plugin: the suction cups (src/vacuum_gripper.cpp)
add_library(vacuum_gripper SHARED src/vacuum_gripper.cpp)
ament_target_dependencies(vacuum_gripper gazebo_dev gazebo_ros rclcpp std_msgs std_srvs)

install(TARGETS vacuum_gripper LIBRARY DESTINATION lib)
install(DIRECTORY urdf DESTINATION share/${PROJECT_NAME})

ament_package()
