/*
 * SteamVR Vulkan presentation compatibility. GPL-2.0-or-later.
 *
 * SteamVR imports its own copy destinations with PREINITIALIZED, then
 * transitions them to GENERAL with read access only before vkCmdCopyImage.
 * See https://github.com/ValveSoftware/openvr/issues/1898 and
 * https://steamcommunity.com/app/250820/discussions/8/4515507601684673978/
 *
 * Supply the runtime with a Vulkan resolver through XR_KHR_vulkan_enable2.
 * The renderer keeps its normal dispatch. All calls still go through the
 * Vulkan loader, including any enabled validation layers.
 */
#include "quakedef.h"
#include "openxr_display.h"
#include <windows.h>

typedef struct steamvr_image_s
{
	VkImage					image;
	struct steamvr_image_s *next;
} steamvr_image_t;

static SRWLOCK					 images_lock = SRWLOCK_INIT;
static steamvr_image_t			*images;
static PFN_vkGetInstanceProcAddr loader_proc;

static qboolean SteamVR_IsCopyTarget (const VkImageCreateInfo *info)
{
	if (info->initialLayout != VK_IMAGE_LAYOUT_PREINITIALIZED || info->tiling != VK_IMAGE_TILING_OPTIMAL ||
		info->usage != (VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT))
		return false;

	for (const VkBaseInStructure *p = info->pNext; p; p = p->pNext)
		if (p->sType == VK_STRUCTURE_TYPE_EXTERNAL_MEMORY_IMAGE_CREATE_INFO)
			return ((const VkExternalMemoryImageCreateInfo *)p)->handleTypes == VK_EXTERNAL_MEMORY_HANDLE_TYPE_D3D11_TEXTURE_KMT_BIT;
	return false;
}

static VKAPI_ATTR VkResult VKAPI_CALL SteamVR_CreateImage (VkDevice device, const VkImageCreateInfo *info, const VkAllocationCallbacks *allocator, VkImage *out)
{
	if (!SteamVR_IsCopyTarget (info))
		return vkCreateImage (device, info, allocator, out);

	// External images require UNDEFINED (VUID-VkImageCreateInfo-pNext-01443).
	VkImageCreateInfo fixed = *info;
	fixed.initialLayout = VK_IMAGE_LAYOUT_UNDEFINED;
	VkResult result = vkCreateImage (device, &fixed, allocator, out);
	if (result == VK_SUCCESS)
	{
		steamvr_image_t *entry = Mem_Alloc (sizeof (*entry));
		if (!entry)
		{
			vkDestroyImage (device, *out, allocator);
			*out = VK_NULL_HANDLE;
			return VK_ERROR_OUT_OF_HOST_MEMORY;
		}
		entry->image = *out;
		AcquireSRWLockExclusive (&images_lock);
		entry->next = images;
		images = entry;
		ReleaseSRWLockExclusive (&images_lock);
	}
	return result;
}

static VKAPI_ATTR void VKAPI_CALL SteamVR_DestroyImage (VkDevice device, VkImage image, const VkAllocationCallbacks *allocator)
{
	AcquireSRWLockExclusive (&images_lock);
	steamvr_image_t **link = &images;
	while (*link && (*link)->image != image)
		link = &(*link)->next;
	steamvr_image_t *entry = *link;
	if (entry)
		*link = entry->next;
	ReleaseSRWLockExclusive (&images_lock);
	if (entry)
		Mem_Free (entry);
	vkDestroyImage (device, image, allocator);
}

static qboolean SteamVR_FixTransition (VkImageMemoryBarrier *barrier)
{
	if (barrier->oldLayout != VK_IMAGE_LAYOUT_PREINITIALIZED)
		return false;

	AcquireSRWLockShared (&images_lock);
	steamvr_image_t *entry = images;
	while (entry && entry->image != barrier->image)
		entry = entry->next;
	const qboolean tracked = entry != NULL;
	ReleaseSRWLockShared (&images_lock);
	if (!tracked)
		return false;

	barrier->oldLayout = VK_IMAGE_LAYOUT_UNDEFINED;
	if (barrier->newLayout == VK_IMAGE_LAYOUT_GENERAL)
		barrier->dstAccessMask |= VK_ACCESS_TRANSFER_WRITE_BIT;
	return true;
}

static VKAPI_ATTR void VKAPI_CALL SteamVR_PipelineBarrier (
	VkCommandBuffer cb, VkPipelineStageFlags src, VkPipelineStageFlags dst, VkDependencyFlags flags, uint32_t memory_count, const VkMemoryBarrier *memory,
	uint32_t buffer_count, const VkBufferMemoryBarrier *buffers, uint32_t image_count, const VkImageMemoryBarrier *barriers)
{
	VkImageMemoryBarrier single, *copy = NULL;
	for (uint32_t i = 0; i < image_count; ++i)
	{
		VkImageMemoryBarrier fixed = barriers[i];
		if (!SteamVR_FixTransition (&fixed))
			continue;
		if (!copy)
		{
			copy = image_count == 1 ? &single : Mem_Alloc (image_count * sizeof (*copy));
			if (!copy)
				Sys_Error ("OpenXR: couldn't allocate SteamVR image barriers");
			memcpy (copy, barriers, image_count * sizeof (*copy));
		}
		copy[i] = fixed;
		if (fixed.newLayout == VK_IMAGE_LAYOUT_GENERAL)
			dst |= VK_PIPELINE_STAGE_TRANSFER_BIT;
	}
	vkCmdPipelineBarrier (cb, src, dst, flags, memory_count, memory, buffer_count, buffers, image_count, copy ? copy : barriers);
	if (copy && copy != &single)
		Mem_Free (copy);
}

static PFN_vkVoidFunction SteamVR_Resolve (const char *name, PFN_vkVoidFunction proc)
{
	if (!proc)
		return NULL;
	if (!strcmp (name, "vkCreateImage"))
		return (PFN_vkVoidFunction)SteamVR_CreateImage;
	if (!strcmp (name, "vkDestroyImage"))
		return (PFN_vkVoidFunction)SteamVR_DestroyImage;
	if (!strcmp (name, "vkCmdPipelineBarrier"))
		return (PFN_vkVoidFunction)SteamVR_PipelineBarrier;
	return proc;
}

static VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL SteamVR_DeviceProc (VkDevice device, const char *name)
{
	return SteamVR_Resolve (name, vkGetDeviceProcAddr (device, name));
}

static VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL SteamVR_InstanceProc (VkInstance instance, const char *name)
{
	PFN_vkVoidFunction proc = loader_proc (instance, name);
	if (proc && !strcmp (name, "vkGetDeviceProcAddr"))
		return (PFN_vkVoidFunction)SteamVR_DeviceProc;
	return SteamVR_Resolve (name, proc);
}

PFN_vkGetInstanceProcAddr OXR_SteamVRVulkanProc (PFN_vkGetInstanceProcAddr get_proc)
{
	loader_proc = get_proc;
	return SteamVR_InstanceProc;
}
