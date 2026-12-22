// (ps5, Grapnel Shot Next) gpu/vk/vk_vma.cpp itself, with the real Vulkan Memory Allocator, over a stand-in for the console's driver:
// one memory in 64 KiB units, an allocation in one piece, and an allowance of what is used and two thirds of the LARGEST FREE PIECE
// (allowance.h). tests/test_vma_console.py builds and runs it, once for each way named on the command line, since the settings are
// read once: console (the rules as they are now), driver (RX_VK_ALLOWED_FREE=0), pc (no count of what is free: any other machine).
#include <algorithm>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <mutex>
#include <string>
#include <vector>
#include "vk_internal.h"
#include <vk_mem_alloc.h>
#include "settings/settings.h"

static int failures;
#define NEED(ok, ...) do { if (!(ok)) { if (failures++ < 20) { std::printf("FAIL line %d: ", __LINE__); std::printf(__VA_ARGS__); std::printf("\n"); } } } while (0)
constexpr uint64_t KB = 1024, MB = KB * KB;

// ---- the renderer's own that vk_vma.cpp asks for ----
namespace mkwvk {
extern VmaAllocator vma;
uint64_t target_block_bytes();
Device dev;
static LsSettings settings{};
const LsSettings& settings_start() { return settings; }
uint64_t test_vram_bytes(uint64_t heap) { return heap; }
static int lines;
void logf(const char* fmt, ...) {
    if (++lines > 60) return;
    va_list v; va_start(v, fmt); std::printf("  log: "); std::vprintf(fmt, v); std::printf("\n"); va_end(v);
}
}
using namespace mkwvk;

// ---- the driver ----
static constexpr uint64_t kUnit = 64 * KB;
static std::vector<bool> taken;          // (a unit of the memory, by anyone)
struct Block { size_t at, n; };
static std::map<uint64_t, Block> blocks;   // (what the driver was asked for, by handle)
static std::map<uint64_t, VkImageCreateInfo> images;
static uint64_t next_handle = 1, driver_used, asks, refused;
static uint64_t free_bytes() { return (uint64_t)std::count(taken.begin(), taken.end(), false) * kUnit; }
static uint64_t largest_piece() {
    uint64_t best = 0, run = 0;
    for (bool t : taken) run = t ? 0 : run + 1, best = std::max(best, run);
    return best * kUnit;
}
static VKAPI_ATTR VkResult VKAPI_CALL allocate(VkDevice, const VkMemoryAllocateInfo* ai, const VkAllocationCallbacks*, VkDeviceMemory* out) {
    const size_t n = (size_t)((ai->allocationSize + kUnit - 1) / kUnit);
    asks++;
    size_t run = 0;
    for (size_t i = taken.size(); i-- > 0;) {   // (from the top, as the console's large ones)
        run = taken[i] ? 0 : run + 1;
        if (run != n) continue;
        for (size_t k = i; k < i + n; k++) taken[k] = true;
        *out = (VkDeviceMemory)next_handle++, blocks[(uint64_t)*out] = {i, n}, driver_used += n * kUnit;
        return VK_SUCCESS;
    }
    return refused++, VK_ERROR_OUT_OF_DEVICE_MEMORY;
}
static VKAPI_ATTR void VKAPI_CALL release(VkDevice, VkDeviceMemory m, const VkAllocationCallbacks*) {
    const auto it = blocks.find((uint64_t)m);
    if (it == blocks.end()) { NEED(!m, "memory freed twice"); return; }
    for (size_t k = 0; k < it->second.n; k++) taken[it->second.at + k] = false;
    driver_used -= it->second.n * kUnit, blocks.erase(it);
}
static void heaps(VkPhysicalDeviceMemoryProperties* m) {
    *m = {};
    m->memoryHeapCount = 2, m->memoryTypeCount = 2;
    m->memoryHeaps[0] = {11712 * MB / 3 * 2, VK_MEMORY_HEAP_DEVICE_LOCAL_BIT}, m->memoryHeaps[1] = {11712 * MB / 3, 0};
    m->memoryTypes[0] = {VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT | VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT, 0};
    m->memoryTypes[1] = {VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT, 1};
}
static VKAPI_ATTR void VKAPI_CALL memory(VkPhysicalDevice, VkPhysicalDeviceMemoryProperties* o) { heaps(o); }
static VKAPI_ATTR void VKAPI_CALL memory2(VkPhysicalDevice, VkPhysicalDeviceMemoryProperties2* o) {
    heaps(&o->memoryProperties);
    for (auto* s = (VkBaseOutStructure*)o->pNext; s; s = s->pNext)
        if (s->sType == VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_MEMORY_BUDGET_PROPERTIES_EXT) {
            auto* b = (VkPhysicalDeviceMemoryBudgetPropertiesEXT*)s;
            const uint64_t piece = largest_piece();   // (RADV's two thirds and a third, of the one number the console gives)
            b->heapUsage[0] = driver_used, b->heapBudget[0] = driver_used + piece / 3 * 2;
            b->heapUsage[1] = 0, b->heapBudget[1] = piece / 3;
        }
}
static VKAPI_ATTR void VKAPI_CALL properties(VkPhysicalDevice, VkPhysicalDeviceProperties* o) {
    *o = {};
    o->apiVersion = VK_API_VERSION_1_3, o->deviceType = VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU;
    o->limits.maxMemoryAllocationCount = 1u << 20, o->limits.bufferImageGranularity = 1, o->limits.nonCoherentAtomSize = 64;
}
static uint64_t bytes_of(const VkImageCreateInfo& ci) {
    return ((uint64_t)ci.extent.width * ci.extent.height * ci.arrayLayers * (ci.format == VK_FORMAT_R16G16B16A16_SFLOAT ? 8 : 4) + 4 * KB - 1) / (4 * KB) * (4 * KB);
}
static VKAPI_ATTR VkResult VKAPI_CALL make_image(VkDevice, const VkImageCreateInfo* ci, const VkAllocationCallbacks*, VkImage* out) {
    return *out = (VkImage)next_handle++, images[(uint64_t)*out] = *ci, VK_SUCCESS;
}
static VKAPI_ATTR void VKAPI_CALL drop_image(VkDevice, VkImage i, const VkAllocationCallbacks*) { images.erase((uint64_t)i); }
static VKAPI_ATTR void VKAPI_CALL image_needs2(VkDevice, const VkImageMemoryRequirementsInfo2* in, VkMemoryRequirements2* o) {
    o->memoryRequirements = {bytes_of(images[(uint64_t)in->image]), 4 * KB, 3};
}
static VKAPI_ATTR void VKAPI_CALL image_needs(VkDevice, VkImage i, VkMemoryRequirements* o) { *o = {bytes_of(images[(uint64_t)i]), 4 * KB, 3}; }
static VKAPI_ATTR void VKAPI_CALL device_image_needs(VkDevice, const VkDeviceImageMemoryRequirements* in, VkMemoryRequirements2* o) {
    o->memoryRequirements = {bytes_of(*in->pCreateInfo), 4 * KB, 3};
}
static VKAPI_ATTR VkResult VKAPI_CALL yes(void) { return VK_SUCCESS; }
static VKAPI_ATTR void VKAPI_CALL nothing(void) {}
static VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL of_device(VkDevice, const char* n);
static PFN_vkVoidFunction find(const char* n) {
    static const std::map<std::string, PFN_vkVoidFunction> all = {
        {"vkGetDeviceProcAddr", (PFN_vkVoidFunction)of_device}, {"vkAllocateMemory", (PFN_vkVoidFunction)allocate},
        {"vkFreeMemory", (PFN_vkVoidFunction)release}, {"vkGetPhysicalDeviceMemoryProperties", (PFN_vkVoidFunction)memory},
        {"vkGetPhysicalDeviceMemoryProperties2", (PFN_vkVoidFunction)memory2}, {"vkGetPhysicalDeviceProperties", (PFN_vkVoidFunction)properties},
        {"vkCreateImage", (PFN_vkVoidFunction)make_image}, {"vkDestroyImage", (PFN_vkVoidFunction)drop_image},
        {"vkGetImageMemoryRequirements2", (PFN_vkVoidFunction)image_needs2}, {"vkGetImageMemoryRequirements", (PFN_vkVoidFunction)image_needs},
        {"vkGetDeviceImageMemoryRequirements", (PFN_vkVoidFunction)device_image_needs}};
    std::string name = n;
    if (name.size() > 3 && name.compare(name.size() - 3, 3, "KHR") == 0) name.resize(name.size() - 3);
    const auto it = all.find(name);
    if (it != all.end()) return it->second;
    return std::strncmp(n, "vkBind", 6) == 0 || std::strncmp(n, "vkCreate", 8) == 0 || std::strncmp(n, "vkMap", 5) == 0 ? (PFN_vkVoidFunction)yes
                                                                                                                      : (PFN_vkVoidFunction)nothing;
}
static VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL of_device(VkDevice, const char* n) { return find(n); }
static VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL of_instance(VkInstance, const char* n) { return find(n); }
namespace vkx {   // (the loader's pointers this one file reads)
decltype(vkFreeMemory) vkFreeMemory = release;
decltype(vkGetDeviceProcAddr) vkGetDeviceProcAddr = of_device;
decltype(vkGetDeviceImageMemoryRequirements) vkGetDeviceImageMemoryRequirements = device_image_needs;
}

struct Image { VkImage image = VK_NULL_HANDLE; VmaAllocation allocation = nullptr; };
static bool make(Image& x, uint32_t side, bool target = false, VkFormat f = VK_FORMAT_R8G8B8A8_UNORM, uint32_t high = 0) {
    VkImageCreateInfo ci{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
    ci.imageType = VK_IMAGE_TYPE_2D, ci.format = f, ci.extent = {side, high ? high : side, 1}, ci.mipLevels = ci.arrayLayers = 1;
    ci.samples = VK_SAMPLE_COUNT_1_BIT, ci.usage = VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT;
    return create_image(ci, x.image, x.allocation, false, target);
}
static void drop(Image& x) {
    if (x.image) destroy_image(x.image, x.allocation);
    x = {};
}
static uint64_t own_memory(const Image& x) {   // (the size of the memory object it is in)
    VmaAllocationInfo2 i{};
    vmaGetAllocationInfo2(vma, x.allocation, &i);
    return i.blockSize;
}
/// The console's memory as it was in Hyrule Castle Town: all taken but `pieces` of `mb` each, held apart by single units
static void memory_in_pieces(uint64_t total_mb, int pieces, uint64_t mb) {
    taken.assign(total_mb * MB / kUnit, true);
    size_t at = 1;
    for (int p = 0; p < pieces; p++, at += 1)
        for (uint64_t k = 0; k < mb * MB / kUnit; k++) taken[at++] = false;
}

int main(int argc, char** argv) {
    const std::string way = argc > 1 ? argv[1] : "console";
    const bool console = way != "pc", by_free = way == "console";
    dev.memory_budget = true, dev.instance = (VkInstance)1, dev.physical = (VkPhysicalDevice)2, dev.device = (VkDevice)3;
    dev.props.deviceType = VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU;
    heaps(&dev.memory);
    settings.image_block_mb = 4;
    memory_in_pieces(2100, 60, 20);   // (1200 MiB free, in pieces of 20)
    NEED(vma_init(of_instance), "no allocator");

    uint64_t used = 0, allowed = 0, block_free = 0;
    const bool known = vram_usage(&used, &allowed, &block_free);
    std::printf("%s: %llu MiB free, the largest piece %llu: %llu MB used of %llu allowed\n", way.c_str(), (unsigned long long)(free_bytes() / MB),
                (unsigned long long)(largest_piece() / MB), (unsigned long long)(used / MB), (unsigned long long)(allowed / MB));
    // (1200 free, less the floor of 192 and 64 more; the driver by itself: two thirds of 20)
    if (by_free) NEED(known && allowed - used == 944 * MB, "%llu MB more allowed", (unsigned long long)((allowed - used) / MB));
    else NEED(allowed - used <= 14 * MB, "%llu MB more allowed", (unsigned long long)((allowed - used) / MB));

    // ---- a scene's textures: 600 of 256 KB to 2.8 MB ----
    std::vector<Image> scene(600);
    for (size_t i = 0; i < scene.size(); i++) NEED(make(scene[i], 256 + (uint32_t)(i * 37 % 600)), "image %zu not made", i);
    uint64_t mine = 0;
    size_t own = 0;
    for (const Image& x : scene) mine += allocation_size(x.allocation), own += own_memory(x) < 2 * allocation_size(x.allocation);
    std::printf("%s: 600 textures, %llu MB: %zu in memory of their own, the driver gave %llu MB in %zu objects\n", way.c_str(), (unsigned long long)(mine / MB),
                own, (unsigned long long)(driver_used / MB), blocks.size());
    if (console) {
        NEED(own == scene.size(), "%zu of them share a block", scene.size() - own);
        NEED(driver_used < mine + 600 * kUnit + MB, "%llu MB taken for %llu", (unsigned long long)(driver_used / MB), (unsigned long long)(mine / MB));
    } else NEED(own < scene.size() - 100, "the fault is not to be seen here: %zu have memory of their own", own);   // (does the test see it?)

    // ---- the small ones' blocks, and the render targets' ----
    std::vector<Image> small(300);
    for (Image& x : small) NEED(make(x, 96), "a small one not made");
    NEED(console ? own_memory(small[0]) == 4 * MB : own_memory(small[0]) >= 8 * MB, "a small image's block has %llu KB",
         (unsigned long long)(own_memory(small[0]) / KB));
    NEED(target_block_bytes() == (console ? 8 : 16) * MB, "the targets' blocks: %llu MB", (unsigned long long)(target_block_bytes() / MB));

    // ---- over the allowance: a place in a block that is there, before memory of its own ----
    if (way == "driver") {
        for (size_t i = 0; i < small.size(); i += 2) drop(small[i]);   // (holes in the blocks, and the last block's end)
        const uint64_t asked = asks;
        Image a, b;
        std::fill(taken.begin(), taken.end(), true);   // (nothing free: what is made now, is made of what there is)
        NEED(make(a, 280), "not made though a block has room");
        NEED(asks > asked && own_memory(a) == 4 * MB, "not in the block that has room");   // (asked for its own first, refused)
        NEED(!make(b, 1600), "made of nothing");
        NEED(!b.image, "and named");
        drop(a);
    }
    for (Image& x : scene) drop(x);
    for (Image& x : small) drop(x);
    std::printf("%s: %d failures\n", way.c_str(), failures);
    return failures != 0;
}
