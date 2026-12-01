/*
 * Copyright (C) 2021 David Rosca
 * Copyright (C) 2026 NoobFromUA
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#define _GNU_SOURCE

#include "vklayer.h"
#include "ipc_client.h"
#include "log.h"
#include "proc_info.h"
#include "protocol.h"

#include <inttypes.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/auxv.h>
#include <time.h>
#include <unistd.h>
#include <vulkan/vk_layer.h>

#define GET_LDT(x) (*(void **)x)
#define MAX_PRESENT_SWAP_SEMAPHORE_COUNT 32
#define GC_FENCE_TIMEOUT_NS UINT64_C(100000000)

static VkPipelineStageFlagBits semaphore_dst_stage_masks[MAX_PRESENT_SWAP_SEMAPHORE_COUNT];
static bool layer_initialized = false;
static bool layer_disabled = false;

struct vk_obj_node {
    uint64_t obj;
    struct vk_obj_node *next;
};

struct vk_obj_list {
    struct vk_obj_node *root;
    pthread_mutex_t mutex;
};

struct vk_swap_data {
    struct vk_obj_node node;
    VkExtent2D image_extent;
    VkFormat format;
    VkColorSpaceKHR color_space;
    uint64_t winid;
    VkImage export_image;
    VkFormat export_format;
    VkDeviceMemory export_mem;
    VkImage *swap_images;
    uint32_t image_count;

    int dmabuf_nfd;
    int dmabuf_fds[4];
    int dmabuf_strides[4];
    int dmabuf_offsets[4];
    uint64_t dmabuf_modifier;
};

struct vk_frame_data {
    VkCommandPool cmd_pool;
    VkCommandBuffer cmd_buffer;
    VkFence fence;
    VkSemaphore semaphore;
    bool cmd_buffer_busy;
};

struct vk_queue_data {
    struct vk_obj_node node;
    uint32_t fam_idx;
    bool supports_transfer;
    struct vk_frame_data *frames;
    uint32_t frame_index;
    uint32_t frame_count;
};

struct vk_surf_data {
    struct vk_obj_node node;
    uint64_t winid;
};

struct vk_inst_data {
    struct vk_obj_node node;
    VkInstance instance;
    bool valid;
    struct vk_inst_funcs funcs;
    struct vk_obj_list surfaces;
};

struct vk_data {
    struct vk_obj_node node;
    VkDevice device;
    VkDriverId driver_id;
    uint8_t device_uuid[16];
    bool valid;
    bool capturing;
    uint32_t captured_gen;
    uint32_t failed_gen;
    uint64_t next_capture_ns;

    struct vk_device_funcs funcs;
    VkPhysicalDevice phy_device;
    struct vk_obj_list swaps;
    struct vk_swap_data *cur_swap;
    struct vk_obj_list queues;
    VkQueue graphics_queue;
    struct vk_inst_data *inst_data;
    VkAllocationCallbacks ac_storage;
    const VkAllocationCallbacks *ac;
};

static struct vk_obj_list instances;
static struct vk_obj_list devices;

static void *vk_alloc(const VkAllocationCallbacks *ac, size_t size,
                      size_t alignment, enum VkSystemAllocationScope scope)
{
    return ac ? ac->pfnAllocation(ac->pUserData, size, alignment, scope) : malloc(size);
}

static void vk_free(const VkAllocationCallbacks *ac, void *memory)
{
    if (!memory) return;
    if (ac)
        ac->pfnFree(ac->pUserData, memory);
    else
        free(memory);
}

static void init_obj_list(struct vk_obj_list *list)
{
    list->root = NULL;
    pthread_mutex_init(&list->mutex, NULL);
}

static void add_obj_data(struct vk_obj_list *list, uint64_t obj, void *data)
{
    pthread_mutex_lock(&list->mutex);
    struct vk_obj_node *node = (struct vk_obj_node *)data;
    node->obj = obj;
    node->next = list->root;
    list->root = node;
    pthread_mutex_unlock(&list->mutex);
}

static struct vk_obj_node *get_obj_data(struct vk_obj_list *list, uint64_t obj)
{
    struct vk_obj_node *found = NULL;
    pthread_mutex_lock(&list->mutex);
    for (struct vk_obj_node *node = list->root; node; node = node->next) {
        if (node->obj == obj) {
            found = node;
            break;
        }
    }
    pthread_mutex_unlock(&list->mutex);
    return found;
}

static struct vk_obj_node *remove_obj_data(struct vk_obj_list *list, uint64_t obj)
{
    struct vk_obj_node *found = NULL;
    pthread_mutex_lock(&list->mutex);
    struct vk_obj_node *prev = NULL;
    struct vk_obj_node *node = list->root;
    while (node) {
        if (node->obj == obj) {
            found = node;
            if (prev)
                prev->next = node->next;
            else
                list->root = node->next;
            break;
        }
        prev = node;
        node = node->next;
    }
    pthread_mutex_unlock(&list->mutex);
    return found;
}

static struct vk_inst_data *get_inst_data(VkInstance inst)
{
    return (struct vk_inst_data *)get_obj_data(&instances, (uintptr_t)GET_LDT(inst));
}

static struct vk_inst_data *get_inst_data_by_phy(VkPhysicalDevice phy)
{
    return (struct vk_inst_data *)get_obj_data(&instances, (uintptr_t)GET_LDT(phy));
}

static struct vk_data *get_device_data(VkDevice dev)
{
    return (struct vk_data *)get_obj_data(&devices, (uintptr_t)GET_LDT(dev));
}

static struct vk_data *get_device_data_by_queue(VkQueue queue)
{
    return (struct vk_data *)get_obj_data(&devices, (uintptr_t)GET_LDT(queue));
}

static void add_queue_data(struct vk_data *data, VkQueue queue, uint32_t fam_idx,
                           bool supports_transfer, bool supports_graphics,
                           const VkAllocationCallbacks *ac)
{
    struct vk_queue_data *qd = vk_alloc(ac, sizeof(*qd), _Alignof(struct vk_queue_data),
                                        VK_SYSTEM_ALLOCATION_SCOPE_DEVICE);
    if (!qd) return;
    memset(qd, 0, sizeof(*qd));
    add_obj_data(&data->queues, (uintptr_t)queue, qd);
    qd->fam_idx = fam_idx;
    qd->supports_transfer = supports_transfer;
    if (supports_graphics) {
        data->graphics_queue = queue;
    }
}

static bool vk_shtex_clear_fence(const struct vk_data *data, struct vk_frame_data *fd)
{
    if (!fd->cmd_buffer_busy) {
        return true;
    }
    VkResult res = data->funcs.WaitForFences(data->device, 1, &fd->fence, VK_TRUE, GC_FENCE_TIMEOUT_NS);
    if (res != VK_SUCCESS) {
        gc_log("WaitForFences bounded wait failed: %s", gc_vk_result_str(res));
        return false;
    }
    res = data->funcs.ResetFences(data->device, 1, &fd->fence);
    if (res != VK_SUCCESS) {
        gc_log("ResetFences failed: %s", gc_vk_result_str(res));
        return false;
    }
    fd->cmd_buffer_busy = false;
    return true;
}

static void vk_shtex_wait_until_idle(struct vk_data *data)
{
    pthread_mutex_lock(&data->queues.mutex);
    for (struct vk_obj_node *n = data->queues.root; n; n = n->next) {
        struct vk_queue_data *qd = (struct vk_queue_data *)n;
        for (uint32_t i = 0; i < qd->frame_count; ++i) {
            if (qd->frames[i].cmd_pool != VK_NULL_HANDLE) {
                vk_shtex_clear_fence(data, &qd->frames[i]);
            }
        }
    }
    pthread_mutex_unlock(&data->queues.mutex);
}

static void vk_shtex_destroy_frame_objects(struct vk_data *data, struct vk_queue_data *qd)
{
    for (uint32_t i = 0; i < qd->frame_count; ++i) {
        struct vk_frame_data *fd = &qd->frames[i];
        vk_shtex_clear_fence(data, fd);
        data->funcs.DestroyFence(data->device, fd->fence, data->ac);
        data->funcs.DestroySemaphore(data->device, fd->semaphore, data->ac);
        data->funcs.DestroyCommandPool(data->device, fd->cmd_pool, data->ac);
    }
    vk_free(data->ac, qd->frames);
    qd->frames = NULL;
    qd->frame_count = 0;
}

static void vk_shtex_free(struct vk_data *data)
{
    vk_shtex_wait_until_idle(data);

    pthread_mutex_lock(&data->swaps.mutex);
    for (struct vk_obj_node *n = data->swaps.root; n; n = n->next) {
        struct vk_swap_data *swap = (struct vk_swap_data *)n;
        if (swap->export_image) {
            data->funcs.DestroyImage(data->device, swap->export_image, data->ac);
            swap->export_image = VK_NULL_HANDLE;
        }
        swap->dmabuf_nfd = 0;
        for (int i = 0; i < 4; ++i) {
            if (swap->dmabuf_fds[i] >= 0) {
                close(swap->dmabuf_fds[i]);
                swap->dmabuf_fds[i] = -1;
            }
        }
        if (swap->export_mem) {
            data->funcs.FreeMemory(data->device, swap->export_mem, NULL);
            swap->export_mem = VK_NULL_HANDLE;
        }
    }
    pthread_mutex_unlock(&data->swaps.mutex);

    data->cur_swap = NULL;
    data->capturing = false;
    data->next_capture_ns = 0;
}

static bool allow_modifier(const struct vk_data *data, uint64_t modifier)
{
    if (data->driver_id == VK_DRIVER_ID_AMD_OPEN_SOURCE ||
        data->driver_id == VK_DRIVER_ID_AMD_PROPRIETARY) {
        return !IS_AMD_FMT_MOD(modifier) || !AMD_FMT_MOD_GET(DCC, modifier);
    }
    return true;
}

static const struct {
    int32_t drm;
    VkFormat vk;
} vk_format_table[] = {
    {DRM_FORMAT_ARGB8888, VK_FORMAT_B8G8R8A8_UNORM},
    {DRM_FORMAT_ARGB8888, VK_FORMAT_B8G8R8A8_SRGB},
    {DRM_FORMAT_XRGB8888, VK_FORMAT_B8G8R8A8_UNORM},
    {DRM_FORMAT_XRGB8888, VK_FORMAT_B8G8R8A8_SRGB},
    {DRM_FORMAT_ABGR8888, VK_FORMAT_R8G8B8A8_UNORM},
    {DRM_FORMAT_ABGR8888, VK_FORMAT_R8G8B8A8_SRGB},
    {DRM_FORMAT_XBGR8888, VK_FORMAT_R8G8B8A8_UNORM},
    {DRM_FORMAT_XBGR8888, VK_FORMAT_R8G8B8A8_SRGB},
    {DRM_FORMAT_ARGB2101010, VK_FORMAT_A2R10G10B10_UNORM_PACK32},
    {DRM_FORMAT_XRGB2101010, VK_FORMAT_A2R10G10B10_UNORM_PACK32},
    {DRM_FORMAT_ABGR2101010, VK_FORMAT_A2B10G10R10_UNORM_PACK32},
    {DRM_FORMAT_XBGR2101010, VK_FORMAT_A2B10G10R10_UNORM_PACK32},
    {DRM_FORMAT_ABGR16161616, VK_FORMAT_R16G16B16A16_UNORM},
    {DRM_FORMAT_XBGR16161616, VK_FORMAT_R16G16B16A16_UNORM},
    {DRM_FORMAT_ABGR16161616F, VK_FORMAT_R16G16B16A16_SFLOAT},
    {DRM_FORMAT_XBGR16161616F, VK_FORMAT_R16G16B16A16_SFLOAT},
};

static int32_t vk_format_to_drm(VkFormat vk)
{
    for (size_t i = 0; i < sizeof(vk_format_table) / sizeof(vk_format_table[0]); ++i) {
        if (vk_format_table[i].vk == vk) {
            return vk_format_table[i].drm;
        }
    }
    return -1;
}

static bool vk_shtex_init_vulkan_tex(struct vk_data *data, struct vk_swap_data *swap, uint32_t *gen_out)
{
    struct vk_device_funcs *funcs = &data->funcs;
    struct vk_inst_funcs *ifuncs = &data->inst_data->funcs;

    bool no_modifiers = false;
    bool linear = false;
    bool map_host = false;
    uint8_t remote_uuid[16] = {0};
    gc_ipc_get_alloc_flags(&no_modifiers, &linear, &map_host, remote_uuid, gen_out);

    const bool same_device = (memcmp(remote_uuid, data->device_uuid, 16) == 0);

    if (vk_format_to_drm(swap->format) != -1) {
        swap->export_format = swap->format;
    } else {
        swap->export_format = VK_FORMAT_B8G8R8A8_UNORM;
    }

    VkExternalMemoryImageCreateInfo ext_mem_image_info = {
        .sType = VK_STRUCTURE_TYPE_EXTERNAL_MEMORY_IMAGE_CREATE_INFO,
        .handleTypes = VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT,
    };

    VkImageCreateInfo img_info = {
        .sType = VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO,
        .pNext = &ext_mem_image_info,
        .imageType = VK_IMAGE_TYPE_2D,
        .format = swap->export_format,
        .mipLevels = 1,
        .arrayLayers = 1,
        .samples = VK_SAMPLE_COUNT_1_BIT,
        .sharingMode = VK_SHARING_MODE_EXCLUSIVE,
        .initialLayout = VK_IMAGE_LAYOUT_UNDEFINED,
        .extent = {swap->image_extent.width, swap->image_extent.height, 1},
        .usage = VK_IMAGE_USAGE_TRANSFER_DST_BIT,
        .tiling = VK_IMAGE_TILING_LINEAR,
    };

    int num_planes = 1;
    uint64_t *image_modifiers = NULL;
    VkImageDrmFormatModifierListCreateInfoEXT image_modifier_list = {0};
    VkDrmFormatModifierPropertiesEXT *modifier_props = NULL;
    uint32_t modifier_prop_count = 0;

    if (!no_modifiers && funcs->GetImageDrmFormatModifierPropertiesEXT &&
        ifuncs->GetPhysicalDeviceFormatProperties2KHR &&
        ifuncs->GetPhysicalDeviceImageFormatProperties2KHR) {
        VkDrmFormatModifierPropertiesListEXT mod_list = {
            .sType = VK_STRUCTURE_TYPE_DRM_FORMAT_MODIFIER_PROPERTIES_LIST_EXT,
        };
        VkFormatProperties2KHR fmt_props = {
            .sType = VK_STRUCTURE_TYPE_FORMAT_PROPERTIES_2,
            .pNext = &mod_list,
        };
        ifuncs->GetPhysicalDeviceFormatProperties2KHR(data->phy_device, img_info.format, &fmt_props);

        if (mod_list.drmFormatModifierCount > 0) {
            modifier_props = vk_alloc(
                data->ac,
                mod_list.drmFormatModifierCount * sizeof(VkDrmFormatModifierPropertiesEXT),
                _Alignof(VkDrmFormatModifierPropertiesEXT),
                VK_SYSTEM_ALLOCATION_SCOPE_COMMAND);
            if (modifier_props) {
                mod_list.pDrmFormatModifierProperties = modifier_props;
                ifuncs->GetPhysicalDeviceFormatProperties2KHR(data->phy_device, img_info.format, &fmt_props);

                for (uint32_t i = 0; i < mod_list.drmFormatModifierCount; ++i) {
                    if (linear && modifier_props[i].drmFormatModifier != DRM_FORMAT_MOD_LINEAR) {
                        continue;
                    }
                    if (!allow_modifier(data, modifier_props[i].drmFormatModifier)) {
                        continue;
                    }
                    VkPhysicalDeviceImageDrmFormatModifierInfoEXT mod_info = {
                        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_IMAGE_DRM_FORMAT_MODIFIER_INFO_EXT,
                        .drmFormatModifier = modifier_props[i].drmFormatModifier,
                        .sharingMode = img_info.sharingMode,
                    };
                    VkPhysicalDeviceImageFormatInfo2 format_info = {
                        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_IMAGE_FORMAT_INFO_2,
                        .pNext = &mod_info,
                        .format = img_info.format,
                        .type = VK_IMAGE_TYPE_2D,
                        .tiling = VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT,
                        .usage = img_info.usage,
                        .flags = img_info.flags,
                    };
                    VkImageFormatProperties2KHR ifp = {.sType = VK_STRUCTURE_TYPE_IMAGE_FORMAT_PROPERTIES_2};
                    if (ifuncs->GetPhysicalDeviceImageFormatProperties2KHR(data->phy_device, &format_info, &ifp) == VK_SUCCESS) {
                        modifier_props[modifier_prop_count++] = modifier_props[i];
                    }
                }

                if (modifier_prop_count > 0) {
                    image_modifiers = vk_alloc(data->ac, sizeof(uint64_t) * modifier_prop_count,
                                               _Alignof(uint64_t), VK_SYSTEM_ALLOCATION_SCOPE_COMMAND);
                    if (image_modifiers) {
                        for (uint32_t i = 0; i < modifier_prop_count; ++i) {
                            image_modifiers[i] = modifier_props[i].drmFormatModifier;
                        }
                        image_modifier_list.sType = VK_STRUCTURE_TYPE_IMAGE_DRM_FORMAT_MODIFIER_LIST_CREATE_INFO_EXT;
                        image_modifier_list.drmFormatModifierCount = modifier_prop_count;
                        image_modifier_list.pDrmFormatModifiers = image_modifiers;
                        img_info.tiling = VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT;
                        ext_mem_image_info.pNext = &image_modifier_list;
                    }
                }
            }
        }
    }

    VkDevice device = data->device;
    VkResult res = funcs->CreateImage(device, &img_info, data->ac, &swap->export_image);
    vk_free(data->ac, image_modifiers);
    if (res != VK_SUCCESS) {
        gc_log("CreateImage failed: %s", gc_vk_result_str(res));
        vk_free(data->ac, modifier_props);
        swap->export_image = VK_NULL_HANDLE;
        return false;
    }

    VkImageMemoryRequirementsInfo2 memri = {
        .sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_REQUIREMENTS_INFO_2,
        .image = swap->export_image,
    };
    VkMemoryDedicatedRequirements mdr = {.sType = VK_STRUCTURE_TYPE_MEMORY_DEDICATED_REQUIREMENTS};
    VkMemoryRequirements2 memr = {.sType = VK_STRUCTURE_TYPE_MEMORY_REQUIREMENTS_2, .pNext = &mdr};
    funcs->GetImageMemoryRequirements2KHR(device, &memri, &memr);

    VkPhysicalDeviceMemoryProperties pdmp;
    ifuncs->GetPhysicalDeviceMemoryProperties(data->phy_device, &pdmp);

    VkExportMemoryAllocateInfo mem_export = {
        .sType = VK_STRUCTURE_TYPE_EXPORT_MEMORY_ALLOCATE_INFO,
        .handleTypes = VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT,
    };
    VkMemoryDedicatedAllocateInfo mem_dedicated = {
        .sType = VK_STRUCTURE_TYPE_MEMORY_DEDICATED_ALLOCATE_INFO,
        .pNext = &mem_export,
        .image = swap->export_image,
    };
    VkMemoryAllocateInfo memi = {
        .sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
        .pNext = &mem_dedicated,
        .allocationSize = memr.memoryRequirements.size,
    };

    uint32_t req_bits = same_device
        ? VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT
        : VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT;
    if (map_host) {
        req_bits = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT |
                   VK_MEMORY_PROPERTY_HOST_COHERENT_BIT |
                   VK_MEMORY_PROPERTY_HOST_CACHED_BIT;
    }

    bool allocated = false;
    for (uint32_t i = 0; i < pdmp.memoryTypeCount; ++i) {
        if ((memr.memoryRequirements.memoryTypeBits & (1u << i)) &&
            (pdmp.memoryTypes[i].propertyFlags & req_bits) == req_bits) {
            memi.memoryTypeIndex = i;
            if (funcs->AllocateMemory(device, &memi, NULL, &swap->export_mem) == VK_SUCCESS) {
                allocated = true;
                break;
            }
        }
    }
    if (!allocated && !map_host) {
        for (uint32_t i = 0; i < pdmp.memoryTypeCount; ++i) {
            if ((memr.memoryRequirements.memoryTypeBits & (1u << i)) &&
                (pdmp.memoryTypes[i].propertyFlags & req_bits) != req_bits) {
                memi.memoryTypeIndex = i;
                if (funcs->AllocateMemory(device, &memi, NULL, &swap->export_mem) == VK_SUCCESS) {
                    allocated = true;
                    break;
                }
            }
        }
    }
    if (!allocated) {
        vk_free(data->ac, modifier_props);
        funcs->DestroyImage(device, swap->export_image, data->ac);
        swap->export_image = VK_NULL_HANDLE;
        return false;
    }

    VkBindImageMemoryInfo bimi = {
        .sType = VK_STRUCTURE_TYPE_BIND_IMAGE_MEMORY_INFO,
        .image = swap->export_image,
        .memory = swap->export_mem,
        .memoryOffset = 0,
    };
    if (funcs->BindImageMemory2KHR(device, 1, &bimi) != VK_SUCCESS) {
        vk_free(data->ac, modifier_props);
        funcs->DestroyImage(device, swap->export_image, data->ac);
        funcs->FreeMemory(device, swap->export_mem, NULL);
        swap->export_image = VK_NULL_HANDLE;
        swap->export_mem = VK_NULL_HANDLE;
        return false;
    }

    int fd = -1;
    VkMemoryGetFdInfoKHR gfdi = {
        .sType = VK_STRUCTURE_TYPE_MEMORY_GET_FD_INFO_KHR,
        .memory = swap->export_mem,
        .handleType = VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT,
    };
    if (funcs->GetMemoryFdKHR(device, &gfdi, &fd) != VK_SUCCESS || fd < 0) {
        vk_free(data->ac, modifier_props);
        funcs->DestroyImage(device, swap->export_image, data->ac);
        funcs->FreeMemory(device, swap->export_mem, NULL);
        swap->export_image = VK_NULL_HANDLE;
        swap->export_mem = VK_NULL_HANDLE;
        return false;
    }

    if (img_info.tiling == VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT &&
        funcs->GetImageDrmFormatModifierPropertiesEXT) {
        VkImageDrmFormatModifierPropertiesEXT imp = {
            .sType = VK_STRUCTURE_TYPE_IMAGE_DRM_FORMAT_MODIFIER_PROPERTIES_EXT,
        };
        if (funcs->GetImageDrmFormatModifierPropertiesEXT(device, swap->export_image, &imp) == VK_SUCCESS) {
            swap->dmabuf_modifier = imp.drmFormatModifier;
            for (uint32_t i = 0; i < modifier_prop_count; ++i) {
                if (modifier_props[i].drmFormatModifier == swap->dmabuf_modifier) {
                    num_planes = (int)modifier_props[i].drmFormatModifierPlaneCount;
                    break;
                }
            }
        } else {
            swap->dmabuf_modifier = DRM_FORMAT_MOD_INVALID;
        }
    } else {
        swap->dmabuf_modifier = DRM_FORMAT_MOD_INVALID;
    }
    vk_free(data->ac, modifier_props);

    if (num_planes < 1) num_planes = 1;
    if (num_planes > 4) num_planes = 4;

    for (int i = 0; i < num_planes; ++i) {
        VkImageSubresource sbr = {
            .aspectMask = (img_info.tiling == VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT)
                ? (VK_IMAGE_ASPECT_MEMORY_PLANE_0_BIT_EXT << i)
                : VK_IMAGE_ASPECT_COLOR_BIT,
        };
        VkSubresourceLayout layout;
        funcs->GetImageSubresourceLayout(device, swap->export_image, &sbr, &layout);
        swap->dmabuf_fds[i] = (i == 0) ? fd : gc_dupfd_cloexec(fd);
        swap->dmabuf_strides[i] = (int)layout.rowPitch;
        swap->dmabuf_offsets[i] = (int)layout.offset;
    }
    swap->dmabuf_nfd = num_planes;
    return true;
}

static bool vk_shtex_init(struct vk_data *data, struct vk_swap_data *swap)
{
    uint32_t gen = 0;
    if (!vk_shtex_init_vulkan_tex(data, swap, &gen)) {
        data->failed_gen = gc_ipc_control_gen();
        return false;
    }

    if (!gc_ipc_send_shtex((int)swap->image_extent.width, (int)swap->image_extent.height,
                           vk_format_to_drm(swap->export_format),
                           swap->dmabuf_strides, swap->dmabuf_offsets,
                           swap->dmabuf_modifier, (uint32_t)swap->winid,
                           false, (uint32_t)swap->color_space,
                           swap->dmabuf_nfd, swap->dmabuf_fds)) {
        data->failed_gen = gc_ipc_control_gen();
        return false;
    }

    data->cur_swap = swap;
    data->capturing = true;
    data->captured_gen = gen;
    data->failed_gen = 0;
    data->next_capture_ns = 0;
    gc_log("Vulkan capture started (%ux%u, mod=%" PRIu64 ", planes=%d)",
           swap->image_extent.width, swap->image_extent.height,
           swap->dmabuf_modifier, swap->dmabuf_nfd);
    return true;
}

static void vk_shtex_create_frame_objects(struct vk_data *data,
                                          struct vk_queue_data *qd,
                                          uint32_t image_count)
{
    qd->frames = vk_alloc(data->ac, image_count * sizeof(struct vk_frame_data),
                          _Alignof(struct vk_frame_data),
                          VK_SYSTEM_ALLOCATION_SCOPE_OBJECT);
    if (!qd->frames) return;
    memset(qd->frames, 0, image_count * sizeof(struct vk_frame_data));
    qd->frame_index = 0;
    qd->frame_count = image_count;

    VkDevice device = data->device;
    for (uint32_t i = 0; i < image_count; ++i) {
        struct vk_frame_data *fd = &qd->frames[i];
        VkCommandPoolCreateInfo cpci = {
            .sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,
            .queueFamilyIndex = qd->fam_idx,
        };
        data->funcs.CreateCommandPool(device, &cpci, data->ac, &fd->cmd_pool);

        VkCommandBufferAllocateInfo cbai = {
            .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
            .commandPool = fd->cmd_pool,
            .level = VK_COMMAND_BUFFER_LEVEL_PRIMARY,
            .commandBufferCount = 1,
        };
        data->funcs.AllocateCommandBuffers(device, &cbai, &fd->cmd_buffer);
        GET_LDT(fd->cmd_buffer) = GET_LDT(device);

        VkFenceCreateInfo fci = {.sType = VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
        data->funcs.CreateFence(device, &fci, data->ac, &fd->fence);

        VkSemaphoreCreateInfo sci = {.sType = VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO};
        data->funcs.CreateSemaphore(device, &sci, data->ac, &fd->semaphore);
    }
}

static void vk_shtex_capture(struct vk_data *data, struct vk_device_funcs *funcs,
                             struct vk_swap_data *swap, uint32_t idx,
                             VkQueue queue, VkPresentInfoKHR *info)
{
    const uint32_t image_index = info->pImageIndices[idx];
    if (image_index >= swap->image_count) return;
    VkImage cur_backbuffer = swap->swap_images[image_index];

    struct vk_queue_data *qd = (struct vk_queue_data *)get_obj_data(&data->queues, (uintptr_t)queue);
    if ((!qd || !qd->supports_transfer) && data->graphics_queue) {
        queue = data->graphics_queue;
        qd = (struct vk_queue_data *)get_obj_data(&data->queues, (uintptr_t)queue);
    }
    if (!qd || !qd->supports_transfer) return;

    if (qd->frame_count < swap->image_count) {
        if (qd->frame_count > 0) {
            vk_shtex_destroy_frame_objects(data, qd);
        }
        vk_shtex_create_frame_objects(data, qd, swap->image_count);
    }
    if (!qd->frames || qd->frame_count == 0) return;

    struct vk_frame_data *fd = &qd->frames[qd->frame_index];
    qd->frame_index = (qd->frame_index + 1) % qd->frame_count;
    if (!vk_shtex_clear_fence(data, fd)) {
        data->failed_gen = gc_ipc_control_gen();
        vk_shtex_free(data);
        return;
    }

    funcs->ResetCommandPool(data->device, fd->cmd_pool, 0);
    VkCommandBufferBeginInfo bi = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO,
        .flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT,
    };
    funcs->BeginCommandBuffer(fd->cmd_buffer, &bi);

    VkImageMemoryBarrier mb[2] = {
        {
            .sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER,
            .srcAccessMask = VK_ACCESS_MEMORY_READ_BIT,
            .dstAccessMask = VK_ACCESS_TRANSFER_READ_BIT,
            .oldLayout = VK_IMAGE_LAYOUT_PRESENT_SRC_KHR,
            .newLayout = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,
            .srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
            .dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
            .image = cur_backbuffer,
            .subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1},
        },
        {
            .sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER,
            .srcAccessMask = 0,
            .dstAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT,
            .oldLayout = VK_IMAGE_LAYOUT_GENERAL,
            .newLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,
            .srcQueueFamilyIndex = VK_QUEUE_FAMILY_EXTERNAL,
            .dstQueueFamilyIndex = qd->fam_idx,
            .image = swap->export_image,
            .subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1},
        },
    };
    funcs->CmdPipelineBarrier(fd->cmd_buffer, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,
                              VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 0, NULL, 0, NULL, 2, mb);

    if (swap->format != swap->export_format) {
        VkImageBlit blt = {
            .srcSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1},
            .srcOffsets = {{0, 0, 0}, {(int32_t)swap->image_extent.width, (int32_t)swap->image_extent.height, 1}},
            .dstSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1},
            .dstOffsets = {{0, 0, 0}, {(int32_t)swap->image_extent.width, (int32_t)swap->image_extent.height, 1}},
        };
        funcs->CmdBlitImage(fd->cmd_buffer, cur_backbuffer, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,
                            swap->export_image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,
                            1, &blt, VK_FILTER_NEAREST);
    } else {
        VkImageCopy cpy = {
            .srcSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1},
            .dstSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1},
            .extent = {swap->image_extent.width, swap->image_extent.height, 1},
        };
        funcs->CmdCopyImage(fd->cmd_buffer, cur_backbuffer, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,
                            swap->export_image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1, &cpy);
    }

    mb[0].srcAccessMask = VK_ACCESS_TRANSFER_READ_BIT;
    mb[0].dstAccessMask = VK_ACCESS_MEMORY_READ_BIT;
    mb[0].oldLayout = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL;
    mb[0].newLayout = VK_IMAGE_LAYOUT_PRESENT_SRC_KHR;

    mb[1].srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
    mb[1].dstAccessMask = 0;
    mb[1].oldLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;
    mb[1].newLayout = VK_IMAGE_LAYOUT_GENERAL;
    mb[1].srcQueueFamilyIndex = qd->fam_idx;
    mb[1].dstQueueFamilyIndex = VK_QUEUE_FAMILY_EXTERNAL;

    funcs->CmdPipelineBarrier(fd->cmd_buffer, VK_PIPELINE_STAGE_TRANSFER_BIT,
                              VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT | VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,
                              0, 0, NULL, 0, NULL, 2, mb);

    funcs->EndCommandBuffer(fd->cmd_buffer);

    VkSubmitInfo submit_info = {
        .sType = VK_STRUCTURE_TYPE_SUBMIT_INFO,
        .commandBufferCount = 1,
        .pCommandBuffers = &fd->cmd_buffer,
    };
    if (info->waitSemaphoreCount <= MAX_PRESENT_SWAP_SEMAPHORE_COUNT) {
        submit_info.waitSemaphoreCount = info->waitSemaphoreCount;
        submit_info.pWaitSemaphores = info->pWaitSemaphores;
        submit_info.pWaitDstStageMask = semaphore_dst_stage_masks;
        submit_info.signalSemaphoreCount = 1;
        submit_info.pSignalSemaphores = &fd->semaphore;

        info->waitSemaphoreCount = 1;
        info->pWaitSemaphores = &fd->semaphore;
    }

    if (funcs->QueueSubmit(queue, 1, &submit_info, fd->fence) == VK_SUCCESS) {
        fd->cmd_buffer_busy = true;
    }
}

static inline bool valid_rect(const struct vk_swap_data *swap)
{
    return swap && swap->image_extent.width >= 64 && swap->image_extent.height >= 64;
}

static uint64_t monotonic_now_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * UINT64_C(1000000000) + (uint64_t)ts.tv_nsec;
}

static uint64_t resolve_capture_interval_ns(void)
{
    uint64_t interval_ns = gc_ipc_frame_interval_ns();
    if (interval_ns == 0) {
        const char *fps_env = getenv("GC_CAPTURE_FPS");
        if (fps_env && fps_env[0]) {
            double fps = atof(fps_env);
            if (fps > 0.0 && fps <= 1000.0) {
                interval_ns = (uint64_t)(1000000000.0 / fps);
            }
        }
    }
    return interval_ns;
}

static void gc_vk_capture(struct vk_data *data, VkQueue queue, VkPresentInfoKHR *info)
{
    struct vk_swap_data *swap = (struct vk_swap_data *)get_obj_data(&data->swaps, (uint64_t)info->pSwapchains[0]);
    if (!swap) return;

    const bool want = gc_ipc_want_capture();
    const uint32_t cur_gen = gc_ipc_control_gen();

    if (data->capturing && swap != data->cur_swap && !valid_rect(swap)) {
        return;
    }

    if (data->capturing && (!want || data->captured_gen != cur_gen || swap != data->cur_swap)) {
        vk_shtex_free(data);
    }

    if (!data->capturing && want && data->failed_gen != cur_gen && valid_rect(swap)) {
        gc_ipc_update_swapchain((uint32_t)swap->winid,
                                swap->image_extent.width, swap->image_extent.height, true);
        if (!vk_shtex_init(data, swap)) {
            vk_shtex_free(data);
        }
    }

    if (data->capturing && swap == data->cur_swap) {
        uint64_t interval_ns = resolve_capture_interval_ns();
        if (interval_ns > 0) {
            uint64_t now = monotonic_now_ns();
            uint64_t tol = interval_ns / 10;
            if (tol > UINT64_C(2000000)) {
                tol = UINT64_C(2000000);
            }
            if (data->next_capture_ns != 0 && now + tol < data->next_capture_ns) {
                return;
            }
            if (data->next_capture_ns == 0 || now > data->next_capture_ns + interval_ns) {
                data->next_capture_ns = now + interval_ns;
            } else {
                data->next_capture_ns += interval_ns;
            }
        }
        vk_shtex_capture(data, &data->funcs, swap, 0, queue, info);
    }
}

static VkResult VKAPI_CALL GC_QueuePresentKHR(VkQueue queue, const VkPresentInfoKHR *info)
{
    struct vk_data *data = get_device_data_by_queue(queue);
    if (!data) {
        return VK_ERROR_DEVICE_LOST;
    }

    if (!data->valid || info->swapchainCount == 0 ||
        (!gc_ipc_want_capture() && !data->capturing)) {
        return data->funcs.QueuePresentKHR(queue, info);
    }

    VkPresentInfoKHR api = *info;
    gc_vk_capture(data, queue, &api);
    return data->funcs.QueuePresentKHR(queue, &api);
}

static bool has_extension(const char *const *exts, uint32_t count, const char *name)
{
    for (uint32_t i = 0; i < count; ++i) {
        if (exts[i] && !strcmp(exts[i], name)) {
            return true;
        }
    }
    return false;
}

static bool ext_props_contain(const VkExtensionProperties *props, uint32_t count, const char *name)
{
    for (uint32_t i = 0; i < count; ++i) {
        if (!strcmp(props[i].extensionName, name)) {
            return true;
        }
    }
    return false;
}

static inline bool is_inst_link_info(VkLayerInstanceCreateInfo *lici)
{
    return lici->sType == VK_STRUCTURE_TYPE_LOADER_INSTANCE_CREATE_INFO &&
           lici->function == VK_LAYER_LINK_INFO;
}

static VkResult VKAPI_CALL GC_CreateInstance(const VkInstanceCreateInfo *info,
                                             const VkAllocationCallbacks *ac,
                                             VkInstance *p_inst)
{
    VkLayerInstanceCreateInfo *lici = (VkLayerInstanceCreateInfo *)info->pNext;
    while (lici && !is_inst_link_info(lici)) {
        lici = (VkLayerInstanceCreateInfo *)lici->pNext;
    }
    if (!lici) {
        return VK_ERROR_INITIALIZATION_FAILED;
    }

    PFN_vkGetInstanceProcAddr gpa = lici->u.pLayerInfo->pfnNextGetInstanceProcAddr;
    VkLayerInstanceLink *next_link = lici->u.pLayerInfo->pNext;
    lici->u.pLayerInfo = next_link;

    struct vk_inst_data *idata = vk_alloc(ac, sizeof(*idata), _Alignof(struct vk_inst_data),
                                          VK_SYSTEM_ALLOCATION_SCOPE_INSTANCE);
    if (!idata) {
        return VK_ERROR_OUT_OF_HOST_MEMORY;
    }
    memset(idata, 0, sizeof(*idata));

    PFN_vkCreateInstance create = (PFN_vkCreateInstance)gpa(NULL, "vkCreateInstance");
    if (!create) {
        vk_free(ac, idata);
        return VK_ERROR_INITIALIZATION_FAILED;
    }

    VkResult res;
    if (layer_disabled) {
        res = create(info, ac, p_inst);
        if (res != VK_SUCCESS) {
            vk_free(ac, idata);
            return res;
        }
        add_obj_data(&instances, (uintptr_t)GET_LDT(*p_inst), idata);
        idata->instance = *p_inst;
        idata->valid = false;
        idata->funcs.GetInstanceProcAddr = gpa;
        idata->funcs.DestroyInstance = (PFN_vkDestroyInstance)gpa(*p_inst, "vkDestroyInstance");
        return res;
    }

    const char *req_inst_exts[] = {
        VK_KHR_EXTERNAL_MEMORY_CAPABILITIES_EXTENSION_NAME,
        VK_KHR_GET_PHYSICAL_DEVICE_PROPERTIES_2_EXTENSION_NAME,
    };
    const size_t n_req = sizeof(req_inst_exts) / sizeof(req_inst_exts[0]);

    /* Never call gpa(NULL, "vkEnumerateInstanceExtensionProperties") here:
     * downstream implicit layers (such as VK_LAYER_MESA_device_select) only
     * accept vkCreateInstance with instance == NULL and crash if queried for
     * other entry points before their instance table is initialized. Instead,
     * request the extensions directly and retry with the original create info
     * (after restoring lici->u.pLayerInfo) if vkCreateInstance fails. */
    const char **exts = malloc(sizeof(char *) * (info->enabledExtensionCount + n_req));
    uint32_t new_count = 0;
    if (exts) {
        if (info->enabledExtensionCount && info->ppEnabledExtensionNames) {
            memcpy(exts, info->ppEnabledExtensionNames, sizeof(char *) * info->enabledExtensionCount);
            new_count = info->enabledExtensionCount;
        }
        for (size_t i = 0; i < n_req; ++i) {
            if (!has_extension(exts, new_count, req_inst_exts[i])) {
                exts[new_count++] = req_inst_exts[i];
            }
        }
    }

    VkInstanceCreateInfo create_info = *info;
    if (exts) {
        create_info.enabledExtensionCount = new_count;
        create_info.ppEnabledExtensionNames = exts;
    }

    res = create(&create_info, ac, p_inst);
    free(exts);

    bool valid = (res == VK_SUCCESS);
    if (!valid) {
        lici->u.pLayerInfo = next_link;
        res = create(info, ac, p_inst);
        if (res != VK_SUCCESS) {
            vk_free(ac, idata);
            return res;
        }
    }

    VkInstance inst = *p_inst;
    add_obj_data(&instances, (uintptr_t)GET_LDT(inst), idata);
    idata->instance = inst;

    struct vk_inst_funcs *ifuncs = &idata->funcs;
    bool funcs_found = true;

#define GETI(x)                                              \
    do {                                                     \
        ifuncs->x = (PFN_vk##x)gpa(inst, "vk" #x);           \
        if (!ifuncs->x) funcs_found = false;                 \
    } while (0)
#define GETI_OPT(x)                                          \
    do {                                                     \
        ifuncs->x = (PFN_vk##x)gpa(inst, "vk" #x);           \
    } while (0)

    GETI(GetInstanceProcAddr);
    GETI(DestroyInstance);
    GETI(GetPhysicalDeviceQueueFamilyProperties);
    GETI(GetPhysicalDeviceMemoryProperties);
    GETI(EnumerateDeviceExtensionProperties);
    GETI_OPT(GetPhysicalDeviceFormatProperties2KHR);
    if (!ifuncs->GetPhysicalDeviceFormatProperties2KHR)
        ifuncs->GetPhysicalDeviceFormatProperties2KHR =
            (PFN_vkGetPhysicalDeviceFormatProperties2KHR)gpa(inst, "vkGetPhysicalDeviceFormatProperties2");
    GETI_OPT(GetPhysicalDeviceImageFormatProperties2KHR);
    if (!ifuncs->GetPhysicalDeviceImageFormatProperties2KHR)
        ifuncs->GetPhysicalDeviceImageFormatProperties2KHR =
            (PFN_vkGetPhysicalDeviceImageFormatProperties2KHR)gpa(inst, "vkGetPhysicalDeviceImageFormatProperties2");
    GETI_OPT(GetPhysicalDeviceProperties2KHR);
    if (!ifuncs->GetPhysicalDeviceProperties2KHR)
        ifuncs->GetPhysicalDeviceProperties2KHR =
            (PFN_vkGetPhysicalDeviceProperties2KHR)gpa(inst, "vkGetPhysicalDeviceProperties2");

#if HAVE_X11_XCB
    GETI_OPT(CreateXcbSurfaceKHR);
#endif
#if HAVE_X11_XLIB
    GETI_OPT(CreateXlibSurfaceKHR);
#endif
    GETI_OPT(DestroySurfaceKHR);

#undef GETI
#undef GETI_OPT

    idata->valid = valid && funcs_found;
    init_obj_list(&idata->surfaces);
    return res;
}

static void VKAPI_CALL GC_DestroyInstance(VkInstance instance, const VkAllocationCallbacks *ac)
{
    struct vk_inst_data *idata = (struct vk_inst_data *)remove_obj_data(&instances, (uintptr_t)GET_LDT(instance));
    if (idata) {
        PFN_vkDestroyInstance destroy = idata->funcs.DestroyInstance;
        vk_free(ac, idata);
        if (destroy) {
            destroy(instance, ac);
        }
    }
}

static inline bool is_device_link_info(VkLayerDeviceCreateInfo *ldci)
{
    return ldci->sType == VK_STRUCTURE_TYPE_LOADER_DEVICE_CREATE_INFO &&
           ldci->function == VK_LAYER_LINK_INFO;
}

static VkResult VKAPI_CALL GC_CreateDevice(VkPhysicalDevice phy_device,
                                           const VkDeviceCreateInfo *info,
                                           const VkAllocationCallbacks *ac,
                                           VkDevice *p_device)
{
    struct vk_inst_data *idata = get_inst_data_by_phy(phy_device);
    if (!idata) {
        return VK_ERROR_INITIALIZATION_FAILED;
    }
    struct vk_inst_funcs *ifuncs = &idata->funcs;

    VkLayerDeviceCreateInfo *ldci = (VkLayerDeviceCreateInfo *)info->pNext;
    while (ldci && !is_device_link_info(ldci)) {
        ldci = (VkLayerDeviceCreateInfo *)ldci->pNext;
    }
    if (!ldci) {
        return VK_ERROR_INITIALIZATION_FAILED;
    }

    PFN_vkGetInstanceProcAddr gipa = ldci->u.pLayerInfo->pfnNextGetInstanceProcAddr;
    PFN_vkGetDeviceProcAddr gdpa = ldci->u.pLayerInfo->pfnNextGetDeviceProcAddr;
    VkLayerDeviceLink *next_link = ldci->u.pLayerInfo->pNext;
    ldci->u.pLayerInfo = next_link;

    PFN_vkCreateDevice createFunc = (PFN_vkCreateDevice)gipa(idata->instance, "vkCreateDevice");
    if (!createFunc) {
        return VK_ERROR_INITIALIZATION_FAILED;
    }

    struct vk_data *data = vk_alloc(ac, sizeof(*data), _Alignof(struct vk_data),
                                    VK_SYSTEM_ALLOCATION_SCOPE_DEVICE);
    if (!data) {
        return VK_ERROR_OUT_OF_HOST_MEMORY;
    }
    memset(data, 0, sizeof(*data));
    init_obj_list(&data->queues);
    init_obj_list(&data->swaps);

    if (layer_disabled || !idata->valid) {
        VkResult res = createFunc(phy_device, info, ac, p_device);
        if (res != VK_SUCCESS) {
            vk_free(ac, data);
            return res;
        }
        add_obj_data(&devices, (uintptr_t)GET_LDT(*p_device), data);
        data->device = *p_device;
        data->valid = false;
        data->funcs.GetDeviceProcAddr = gdpa;
        data->funcs.DestroyDevice = (PFN_vkDestroyDevice)gdpa(*p_device, "vkDestroyDevice");
        return res;
    }

    uint32_t dev_ext_count = 0;
    VkExtensionProperties *dev_exts = NULL;
    if (ifuncs->EnumerateDeviceExtensionProperties(phy_device, NULL, &dev_ext_count, NULL) == VK_SUCCESS &&
        dev_ext_count > 0) {
        dev_exts = malloc(sizeof(VkExtensionProperties) * dev_ext_count);
        if (dev_exts &&
            ifuncs->EnumerateDeviceExtensionProperties(phy_device, NULL, &dev_ext_count, dev_exts) != VK_SUCCESS) {
            free(dev_exts);
            dev_exts = NULL;
            dev_ext_count = 0;
        }
    }

    const bool has_dmabuf = dev_exts && ext_props_contain(dev_exts, dev_ext_count,
                                                          VK_EXT_EXTERNAL_MEMORY_DMA_BUF_EXTENSION_NAME);

    const char *req_dev_exts[] = {
        VK_KHR_BIND_MEMORY_2_EXTENSION_NAME,
        VK_KHR_GET_MEMORY_REQUIREMENTS_2_EXTENSION_NAME,
        VK_KHR_EXTERNAL_MEMORY_EXTENSION_NAME,
        VK_KHR_EXTERNAL_MEMORY_FD_EXTENSION_NAME,
        VK_EXT_EXTERNAL_MEMORY_DMA_BUF_EXTENSION_NAME,
        VK_KHR_MAINTENANCE1_EXTENSION_NAME,
        VK_KHR_IMAGE_FORMAT_LIST_EXTENSION_NAME,
        VK_KHR_SAMPLER_YCBCR_CONVERSION_EXTENSION_NAME,
        VK_KHR_DEDICATED_ALLOCATION_EXTENSION_NAME,
        VK_EXT_IMAGE_DRM_FORMAT_MODIFIER_EXTENSION_NAME,
        VK_KHR_DRIVER_PROPERTIES_EXTENSION_NAME,
    };
    const size_t n_req = sizeof(req_dev_exts) / sizeof(req_dev_exts[0]);

    VkResult ret;
    bool ext_added_ok = false;

    if (has_dmabuf) {
        const char **exts = malloc(sizeof(char *) * (info->enabledExtensionCount + n_req));
        uint32_t new_count = 0;
        if (exts) {
            if (info->enabledExtensionCount && info->ppEnabledExtensionNames) {
                memcpy(exts, info->ppEnabledExtensionNames, sizeof(char *) * info->enabledExtensionCount);
                new_count = info->enabledExtensionCount;
            }
            for (size_t i = 0; i < n_req; ++i) {
                if (!has_extension(exts, new_count, req_dev_exts[i]) &&
                    ext_props_contain(dev_exts, dev_ext_count, req_dev_exts[i])) {
                    exts[new_count++] = req_dev_exts[i];
                }
            }
        }
        VkDeviceCreateInfo create_info = *info;
        if (exts) {
            create_info.enabledExtensionCount = new_count;
            create_info.ppEnabledExtensionNames = exts;
        }
        ret = createFunc(phy_device, &create_info, ac, p_device);
        free(exts);
        if (ret == VK_SUCCESS) {
            ext_added_ok = true;
        } else {
            ldci->u.pLayerInfo = next_link;
            ret = createFunc(phy_device, info, ac, p_device);
        }
    } else {
        ret = createFunc(phy_device, info, ac, p_device);
    }

    free(dev_exts);

    if (ret != VK_SUCCESS) {
        vk_free(ac, data);
        return ret;
    }

    VkDevice device = *p_device;
    add_obj_data(&devices, (uintptr_t)GET_LDT(device), data);
    data->device = device;
    data->phy_device = phy_device;
    data->inst_data = idata;
    if (ac) {
        data->ac_storage = *ac;
        data->ac = &data->ac_storage;
    }

    struct vk_device_funcs *df = &data->funcs;
    bool funcs_found = true;

#define GETD(x)                                              \
    do {                                                     \
        df->x = (PFN_vk##x)gdpa(device, "vk" #x);            \
        if (!df->x) funcs_found = false;                     \
    } while (0)
#define GETD_OPT(x)                                          \
    do {                                                     \
        df->x = (PFN_vk##x)gdpa(device, "vk" #x);            \
    } while (0)

    GETD(GetDeviceProcAddr);
    GETD(DestroyDevice);
    GETD_OPT(CreateSwapchainKHR);
    GETD_OPT(DestroySwapchainKHR);
    GETD_OPT(QueuePresentKHR);
    GETD_OPT(GetSwapchainImagesKHR);
    GETD(AllocateMemory);
    GETD(FreeMemory);
    GETD(CreateImage);
    GETD(DestroyImage);
    GETD(ResetCommandPool);
    GETD(BeginCommandBuffer);
    GETD(EndCommandBuffer);
    GETD(CmdCopyImage);
    GETD(CmdBlitImage);
    GETD(CmdPipelineBarrier);
    GETD(GetDeviceQueue);
    GETD(QueueSubmit);
    GETD(CreateCommandPool);
    GETD(DestroyCommandPool);
    GETD(AllocateCommandBuffers);
    GETD(CreateFence);
    GETD(DestroyFence);
    GETD(WaitForFences);
    GETD(ResetFences);
    GETD(GetImageSubresourceLayout);
    GETD(CreateSemaphore);
    GETD(DestroySemaphore);

    GETD_OPT(BindImageMemory2KHR);
    if (!df->BindImageMemory2KHR)
        df->BindImageMemory2KHR = (PFN_vkBindImageMemory2KHR)gdpa(device, "vkBindImageMemory2");

    GETD_OPT(GetImageMemoryRequirements2KHR);
    if (!df->GetImageMemoryRequirements2KHR)
        df->GetImageMemoryRequirements2KHR =
            (PFN_vkGetImageMemoryRequirements2KHR)gdpa(device, "vkGetImageMemoryRequirements2");

    GETD_OPT(GetMemoryFdKHR);
    GETD_OPT(GetImageDrmFormatModifierPropertiesEXT);

#undef GETD
#undef GETD_OPT

    if (!ext_added_ok || !funcs_found || !df->GetMemoryFdKHR ||
        !df->BindImageMemory2KHR || !df->GetImageMemoryRequirements2KHR ||
        !df->CreateSwapchainKHR || !df->QueuePresentKHR) {
        data->valid = false;
        return ret;
    }

    uint32_t qf_count = 0;
    ifuncs->GetPhysicalDeviceQueueFamilyProperties(phy_device, &qf_count, NULL);
    VkQueueFamilyProperties *qf_props = malloc(sizeof(VkQueueFamilyProperties) * qf_count);
    if (qf_props) {
        ifuncs->GetPhysicalDeviceQueueFamilyProperties(phy_device, &qf_count, qf_props);
        for (uint32_t i = 0; i < info->queueCreateInfoCount; ++i) {
            const VkDeviceQueueCreateInfo *qi = &info->pQueueCreateInfos[i];
            for (uint32_t q = 0; q < qi->queueCount; ++q) {
                VkQueue queue = VK_NULL_HANDLE;
                df->GetDeviceQueue(device, qi->queueFamilyIndex, q, &queue);
                bool xfer = (qf_props[qi->queueFamilyIndex].queueFlags &
                             (VK_QUEUE_GRAPHICS_BIT | VK_QUEUE_COMPUTE_BIT | VK_QUEUE_TRANSFER_BIT)) != 0;
                bool gfx = (qf_props[qi->queueFamilyIndex].queueFlags & VK_QUEUE_GRAPHICS_BIT) != 0;
                add_queue_data(data, queue, qi->queueFamilyIndex, xfer, gfx, ac);
            }
        }
        free(qf_props);
    }

    if (ifuncs->GetPhysicalDeviceProperties2KHR) {
        VkPhysicalDeviceDriverProperties pdrv = {.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DRIVER_PROPERTIES};
        VkPhysicalDeviceIDProperties pid = {
            .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ID_PROPERTIES,
            .pNext = &pdrv,
        };
        VkPhysicalDeviceProperties2 props = {
            .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2,
            .pNext = &pid,
        };
        ifuncs->GetPhysicalDeviceProperties2KHR(phy_device, &props);
        data->driver_id = pdrv.driverID;
        memcpy(data->device_uuid, pid.deviceUUID, 16);
    }

    data->valid = true;
    return ret;
}

static void VKAPI_CALL GC_DestroyDevice(VkDevice device, const VkAllocationCallbacks *ac)
{
    struct vk_data *data = (struct vk_data *)remove_obj_data(&devices, (uintptr_t)GET_LDT(device));
    if (!data) return;

    if (data->valid) {
        pthread_mutex_lock(&data->queues.mutex);
        while (data->queues.root) {
            struct vk_queue_data *qd = (struct vk_queue_data *)data->queues.root;
            data->queues.root = qd->node.next;
            vk_shtex_destroy_frame_objects(data, qd);
            vk_free(ac, qd);
        }
        pthread_mutex_unlock(&data->queues.mutex);
    }

    PFN_vkDestroyDevice destroy = data->funcs.DestroyDevice;
    vk_free(ac, data);
    if (destroy) {
        destroy(device, ac);
    }
}

static uint64_t find_surf_winid(struct vk_inst_data *idata, VkSurfaceKHR surf)
{
    struct vk_surf_data *sd = (struct vk_surf_data *)get_obj_data(&idata->surfaces, (uint64_t)surf);
    return sd ? sd->winid : 0;
}

static VkResult VKAPI_CALL GC_CreateSwapchainKHR(VkDevice device,
                                                 const VkSwapchainCreateInfoKHR *cinfo,
                                                 const VkAllocationCallbacks *ac,
                                                 VkSwapchainKHR *p_sc)
{
    struct vk_data *data = get_device_data(device);
    if (!data) {
        return VK_ERROR_INITIALIZATION_FAILED;
    }
    struct vk_device_funcs *funcs = &data->funcs;
    if (!data->valid) {
        return funcs->CreateSwapchainKHR(device, cinfo, ac, p_sc);
    }

    VkSwapchainCreateInfoKHR info = *cinfo;
    info.imageUsage |= VK_IMAGE_USAGE_TRANSFER_SRC_BIT;
    VkResult res = funcs->CreateSwapchainKHR(device, &info, ac, p_sc);
    if (res != VK_SUCCESS) {
        return funcs->CreateSwapchainKHR(device, cinfo, ac, p_sc);
    }

    VkSwapchainKHR sc = *p_sc;
    uint32_t count = 0;
    res = funcs->GetSwapchainImagesKHR(device, sc, &count, NULL);
    if (res == VK_SUCCESS && count > 0) {
        struct vk_swap_data *swap = vk_alloc(ac, sizeof(*swap), _Alignof(struct vk_swap_data),
                                             VK_SYSTEM_ALLOCATION_SCOPE_OBJECT);
        if (swap) {
            memset(swap, 0, sizeof(*swap));
            memset(swap->dmabuf_fds, -1, sizeof(swap->dmabuf_fds));
            swap->swap_images = vk_alloc(ac, count * sizeof(VkImage), _Alignof(VkImage),
                                         VK_SYSTEM_ALLOCATION_SCOPE_OBJECT);
            if (swap->swap_images &&
                funcs->GetSwapchainImagesKHR(device, sc, &count, swap->swap_images) == VK_SUCCESS) {
                swap->image_extent = cinfo->imageExtent;
                swap->format = cinfo->imageFormat;
                swap->color_space = cinfo->imageColorSpace;
                swap->winid = find_surf_winid(data->inst_data, cinfo->surface);
                swap->image_count = count;
                add_obj_data(&data->swaps, (uint64_t)sc, swap);

                if (valid_rect(swap)) {
                    gc_ipc_ensure_started();
                    gc_ipc_update_swapchain((uint32_t)swap->winid,
                                            swap->image_extent.width,
                                            swap->image_extent.height, true);
                }
            } else {
                vk_free(ac, swap->swap_images);
                vk_free(ac, swap);
            }
        }
    }
    return VK_SUCCESS;
}

static void VKAPI_CALL GC_DestroySwapchainKHR(VkDevice device, VkSwapchainKHR sc,
                                              const VkAllocationCallbacks *ac)
{
    struct vk_data *data = get_device_data(device);
    if (!data) {
        return;
    }
    PFN_vkDestroySwapchainKHR destroy = data->funcs.DestroySwapchainKHR;

    if (sc != VK_NULL_HANDLE && data->valid) {
        struct vk_swap_data *swap = (struct vk_swap_data *)get_obj_data(&data->swaps, (uint64_t)sc);
        if (swap) {
            if (data->cur_swap == swap) {
                vk_shtex_free(data);
            }
            remove_obj_data(&data->swaps, (uint64_t)sc);
            vk_free(ac, swap->swap_images);
            vk_free(ac, swap);

            bool any_left = false;
            pthread_mutex_lock(&data->swaps.mutex);
            for (struct vk_obj_node *n = data->swaps.root; n; n = n->next) {
                if (valid_rect((struct vk_swap_data *)n)) {
                    any_left = true;
                    break;
                }
            }
            pthread_mutex_unlock(&data->swaps.mutex);
            if (!any_left) {
                gc_ipc_update_swapchain(0, 0, 0, false);
            }
        }
    }
    destroy(device, sc, ac);
}

#if HAVE_X11_XCB
static VkResult VKAPI_CALL GC_CreateXcbSurfaceKHR(VkInstance inst,
                                                  const VkXcbSurfaceCreateInfoKHR *info,
                                                  const VkAllocationCallbacks *ac,
                                                  VkSurfaceKHR *surf)
{
    struct vk_inst_data *idata = get_inst_data(inst);
    VkResult res = idata->funcs.CreateXcbSurfaceKHR(inst, info, ac, surf);
    if (res == VK_SUCCESS && idata->valid) {
        struct vk_surf_data *sd = vk_alloc(ac, sizeof(*sd), _Alignof(struct vk_surf_data),
                                           VK_SYSTEM_ALLOCATION_SCOPE_OBJECT);
        if (sd) {
            sd->winid = info->window;
            add_obj_data(&idata->surfaces, (uint64_t)*surf, sd);
        }
    }
    return res;
}
#endif

#if HAVE_X11_XLIB
static VkResult VKAPI_CALL GC_CreateXlibSurfaceKHR(VkInstance inst,
                                                   const VkXlibSurfaceCreateInfoKHR *info,
                                                   const VkAllocationCallbacks *ac,
                                                   VkSurfaceKHR *surf)
{
    struct vk_inst_data *idata = get_inst_data(inst);
    VkResult res = idata->funcs.CreateXlibSurfaceKHR(inst, info, ac, surf);
    if (res == VK_SUCCESS && idata->valid) {
        struct vk_surf_data *sd = vk_alloc(ac, sizeof(*sd), _Alignof(struct vk_surf_data),
                                           VK_SYSTEM_ALLOCATION_SCOPE_OBJECT);
        if (sd) {
            sd->winid = info->window;
            add_obj_data(&idata->surfaces, (uint64_t)*surf, sd);
        }
    }
    return res;
}
#endif

static void VKAPI_CALL GC_DestroySurfaceKHR(VkInstance inst, VkSurfaceKHR surf,
                                            const VkAllocationCallbacks *ac)
{
    struct vk_inst_data *idata = get_inst_data(inst);
    PFN_vkDestroySurfaceKHR destroy = idata->funcs.DestroySurfaceKHR;
    if (surf != VK_NULL_HANDLE && idata->valid) {
        struct vk_surf_data *sd = (struct vk_surf_data *)remove_obj_data(&idata->surfaces, (uint64_t)surf);
        vk_free(ac, sd);
    }
    if (destroy) {
        destroy(inst, surf, ac);
    }
}

#define GETPROC(func) \
    if (!strcmp(pName, "vk" #func)) return (PFN_vkVoidFunction)&GC_##func
#define GETPROC_IF(func) \
    if (!strcmp(pName, "vk" #func)) return (funcs && funcs->func) ? (PFN_vkVoidFunction)&GC_##func : NULL

static PFN_vkVoidFunction VKAPI_CALL GC_GetDeviceProcAddr(VkDevice device, const char *pName)
{
    struct vk_data *data = get_device_data(device);
    struct vk_device_funcs *funcs = data ? &data->funcs : NULL;

    GETPROC(GetDeviceProcAddr);
    GETPROC(DestroyDevice);
    if (data && data->valid) {
        GETPROC_IF(CreateSwapchainKHR);
        GETPROC_IF(DestroySwapchainKHR);
        GETPROC_IF(QueuePresentKHR);
    }

    if (!funcs || !funcs->GetDeviceProcAddr) {
        return NULL;
    }
    return funcs->GetDeviceProcAddr(device, pName);
}

static PFN_vkVoidFunction VKAPI_CALL GC_GetInstanceProcAddr(VkInstance instance, const char *pName)
{
    GETPROC(GetInstanceProcAddr);
    GETPROC(CreateInstance);

    struct vk_inst_data *idata = instance ? get_inst_data(instance) : NULL;
    struct vk_inst_funcs *funcs = idata ? &idata->funcs : NULL;

    GETPROC(DestroyInstance);
    GETPROC(GetDeviceProcAddr);
    GETPROC(CreateDevice);
    GETPROC(DestroyDevice);

    if (idata && idata->valid && !layer_disabled) {
#if HAVE_X11_XCB
        GETPROC_IF(CreateXcbSurfaceKHR);
#endif
#if HAVE_X11_XLIB
        GETPROC_IF(CreateXlibSurfaceKHR);
#endif
        GETPROC_IF(DestroySurfaceKHR);
    }

    if (!funcs || !funcs->GetInstanceProcAddr) {
        return NULL;
    }
    return funcs->GetInstanceProcAddr(instance, pName);
}

#undef GETPROC
#undef GETPROC_IF

VKAPI_ATTR VkResult VKAPI_CALL GameCapture_Negotiate(VkNegotiateLayerInterface *nli)
{
    if (geteuid() == 0 || getuid() != geteuid() ||
        getgid() != getegid() || getauxval(AT_SECURE) != 0) {
        return VK_ERROR_INITIALIZATION_FAILED;
    }

    if (nli->loaderLayerInterfaceVersion >= 2) {
        nli->sType = LAYER_NEGOTIATE_INTERFACE_STRUCT;
        nli->pNext = NULL;
        nli->pfnGetInstanceProcAddr = GC_GetInstanceProcAddr;
        nli->pfnGetDeviceProcAddr = GC_GetDeviceProcAddr;
        nli->pfnGetPhysicalDeviceProcAddr = NULL;
    }

    const uint32_t cur_ver = CURRENT_LOADER_LAYER_INTERFACE_VERSION;
    if (nli->loaderLayerInterfaceVersion > cur_ver) {
        nli->loaderLayerInterfaceVersion = cur_ver;
    }

    if (!layer_initialized) {
        layer_initialized = true;
        init_obj_list(&instances);
        init_obj_list(&devices);

        const char *dis = getenv("DISABLE_GAME_CAPTURE");
        const char *en = getenv("NFUA_GAMECAPTURE");
        if ((dis && atoi(dis) == 1) || (en && strcmp(en, "0") == 0)) {
            layer_disabled = true;
        } else {
            char self_exe[128] = {0};
            if (gc_get_pid_exe(0, self_exe, sizeof(self_exe)) &&
                gc_is_process_denylisted(self_exe)) {
                layer_disabled = true;
                gc_log("Process '%s' denylisted; layer passthrough active", self_exe);
            }
        }

        for (int i = 0; i < MAX_PRESENT_SWAP_SEMAPHORE_COUNT; ++i) {
            semaphore_dst_stage_masks[i] = VK_PIPELINE_STAGE_TRANSFER_BIT;
        }
    }

    return VK_SUCCESS;
}

VKAPI_ATTR VkResult VKAPI_CALL vkNegotiateLoaderLayerInterfaceVersion(VkNegotiateLayerInterface *nli)
{
    return GameCapture_Negotiate(nli);
}
