/*
 * Copyright (C) 2021 David Rosca
 * Copyright (C) 2026 NoobFromUA
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#pragma once

#include <stdbool.h>
#include <vulkan/vulkan.h>

#if HAVE_X11_XCB
#include <xcb/xcb.h>
#include <vulkan/vulkan_xcb.h>
#endif
#if HAVE_X11_XLIB
#include <X11/Xlib.h>
#include <vulkan/vulkan_xlib.h>
#endif

#ifndef VK_EXT_image_drm_format_modifier
#define VK_EXT_image_drm_format_modifier 1
#define VK_EXT_IMAGE_DRM_FORMAT_MODIFIER_EXTENSION_NAME "VK_EXT_image_drm_format_modifier"

#define VK_ERROR_INVALID_DRM_FORMAT_MODIFIER_PLANE_LAYOUT_EXT -1000158000
#define VK_STRUCTURE_TYPE_DRM_FORMAT_MODIFIER_PROPERTIES_LIST_EXT 1000158000
#define VK_STRUCTURE_TYPE_IMAGE_DRM_FORMAT_MODIFIER_LIST_CREATE_INFO_EXT 1000158003
#define VK_STRUCTURE_TYPE_IMAGE_DRM_FORMAT_MODIFIER_PROPERTIES_EXT 1000158005
#define VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_IMAGE_DRM_FORMAT_MODIFIER_INFO_EXT 1000158002
#define VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT 1000158000

typedef struct VkDrmFormatModifierPropertiesEXT {
    uint64_t drmFormatModifier;
    uint32_t drmFormatModifierPlaneCount;
    VkFormatFeatureFlags drmFormatModifierTilingFeatures;
} VkDrmFormatModifierPropertiesEXT;

typedef struct VkDrmFormatModifierPropertiesListEXT {
    VkStructureType sType;
    void *pNext;
    uint32_t drmFormatModifierCount;
    VkDrmFormatModifierPropertiesEXT *pDrmFormatModifierProperties;
} VkDrmFormatModifierPropertiesListEXT;

typedef struct VkPhysicalDeviceImageDrmFormatModifierInfoEXT {
    VkStructureType sType;
    const void *pNext;
    uint64_t drmFormatModifier;
    VkSharingMode sharingMode;
    uint32_t queueFamilyIndexCount;
    const uint32_t *pQueueFamilyIndices;
} VkPhysicalDeviceImageDrmFormatModifierInfoEXT;

typedef struct VkImageDrmFormatModifierListCreateInfoEXT {
    VkStructureType sType;
    const void *pNext;
    uint32_t drmFormatModifierCount;
    const uint64_t *pDrmFormatModifiers;
} VkImageDrmFormatModifierListCreateInfoEXT;

typedef struct VkImageDrmFormatModifierPropertiesEXT {
    VkStructureType sType;
    void *pNext;
    uint64_t drmFormatModifier;
} VkImageDrmFormatModifierPropertiesEXT;

typedef VkResult (VKAPI_PTR *PFN_vkGetImageDrmFormatModifierPropertiesEXT)(
    VkDevice device, VkImage image, VkImageDrmFormatModifierPropertiesEXT *pProperties);
#endif

#define DEF_FUNC(x) PFN_vk##x x

struct vk_inst_funcs {
    DEF_FUNC(GetInstanceProcAddr);
    DEF_FUNC(DestroyInstance);
    DEF_FUNC(GetPhysicalDeviceQueueFamilyProperties);
    DEF_FUNC(GetPhysicalDeviceMemoryProperties);
    DEF_FUNC(GetPhysicalDeviceFormatProperties2KHR);
    DEF_FUNC(GetPhysicalDeviceImageFormatProperties2KHR);
    DEF_FUNC(GetPhysicalDeviceProperties2KHR);
    DEF_FUNC(EnumerateDeviceExtensionProperties);
#if HAVE_X11_XCB
    DEF_FUNC(CreateXcbSurfaceKHR);
#endif
#if HAVE_X11_XLIB
    DEF_FUNC(CreateXlibSurfaceKHR);
#endif
    DEF_FUNC(DestroySurfaceKHR);
};

struct vk_device_funcs {
    DEF_FUNC(GetDeviceProcAddr);
    DEF_FUNC(DestroyDevice);
    DEF_FUNC(CreateSwapchainKHR);
    DEF_FUNC(DestroySwapchainKHR);
    DEF_FUNC(QueuePresentKHR);
    DEF_FUNC(AllocateMemory);
    DEF_FUNC(FreeMemory);
    DEF_FUNC(BindImageMemory2KHR);
    DEF_FUNC(GetSwapchainImagesKHR);
    DEF_FUNC(CreateImage);
    DEF_FUNC(DestroyImage);
    DEF_FUNC(GetImageMemoryRequirements2KHR);
    DEF_FUNC(ResetCommandPool);
    DEF_FUNC(BeginCommandBuffer);
    DEF_FUNC(EndCommandBuffer);
    DEF_FUNC(CmdCopyImage);
    DEF_FUNC(CmdBlitImage);
    DEF_FUNC(CmdPipelineBarrier);
    DEF_FUNC(GetDeviceQueue);
    DEF_FUNC(QueueSubmit);
    DEF_FUNC(CreateCommandPool);
    DEF_FUNC(DestroyCommandPool);
    DEF_FUNC(AllocateCommandBuffers);
    DEF_FUNC(CreateFence);
    DEF_FUNC(DestroyFence);
    DEF_FUNC(WaitForFences);
    DEF_FUNC(ResetFences);
    DEF_FUNC(GetImageSubresourceLayout);
    DEF_FUNC(GetMemoryFdKHR);
    DEF_FUNC(GetImageDrmFormatModifierPropertiesEXT);
    DEF_FUNC(CreateSemaphore);
    DEF_FUNC(DestroySemaphore);
};

#undef DEF_FUNC

static inline const char *gc_vk_result_str(VkResult result)
{
    switch (result) {
#define VAL(x) case x: return #x
    VAL(VK_SUCCESS);
    VAL(VK_NOT_READY);
    VAL(VK_TIMEOUT);
    VAL(VK_INCOMPLETE);
    VAL(VK_ERROR_OUT_OF_HOST_MEMORY);
    VAL(VK_ERROR_OUT_OF_DEVICE_MEMORY);
    VAL(VK_ERROR_INITIALIZATION_FAILED);
    VAL(VK_ERROR_DEVICE_LOST);
    VAL(VK_ERROR_MEMORY_MAP_FAILED);
    VAL(VK_ERROR_LAYER_NOT_PRESENT);
    VAL(VK_ERROR_EXTENSION_NOT_PRESENT);
    VAL(VK_ERROR_FEATURE_NOT_PRESENT);
    VAL(VK_ERROR_INCOMPATIBLE_DRIVER);
    VAL(VK_ERROR_TOO_MANY_OBJECTS);
    VAL(VK_ERROR_FORMAT_NOT_SUPPORTED);
    VAL(VK_ERROR_INVALID_EXTERNAL_HANDLE);
    VAL(VK_ERROR_SURFACE_LOST_KHR);
    VAL(VK_SUBOPTIMAL_KHR);
    VAL(VK_ERROR_OUT_OF_DATE_KHR);
#undef VAL
    default: return "VkResult";
    }
}
