<template>
  <component
    :is="compact ? 'details' : 'nav'"
    v-if="visible && items.length"
    ref="outline"
    :class="sidebar ? 'chapter-outline' : compact ? 'mobile-outline' : 'page-outline'"
    :aria-label="sidebar ? '当前文章小节' : '本页目录'"
  >
    <summary v-if="compact">本页目录</summary>
    <p v-else-if="!sidebar" class="outline-title">本页内容</p>
    <ul class="outline-list">
      <li
        v-for="item in visibleItems"
        :key="item.link"
        :class="{ 'outline-child': item.parent, 'outline-parent': item.link === active?.parent }"
      >
        <a
          :href="item.link"
          :class="{ active: item === active }"
          :aria-current="item === active ? 'location' : undefined"
          @click="navigate($event, item)"
        >{{ item.title }}</a>
      </li>
    </ul>
  </component>
</template>

<script setup>
import { computed, inject, nextTick, onMounted, onUnmounted, ref, shallowRef, watch } from 'vue'
import { usePageData, usePageFrontmatter } from '@vuepress/client'
import { useRoute, useRouter } from 'vue-router'

const props = defineProps({ compact: Boolean, sidebar: Boolean })
const page = usePageData()
const frontmatter = usePageFrontmatter()
const route = useRoute()
const router = useRouter()
const outline = ref(null)
const active = shallowRef(null)
const visible = computed(() => frontmatter.value.articleIndex !== true && frontmatter.value.sidebar !== false)
const items = computed(() => {
  const headers = page.value.headers ?? []
  const sections = headers[0]?.level === 1 ? headers[0].children ?? [] : headers
  return sections.flatMap((section) => [
    section,
    ...(section.children ?? []).map((child) => ({ ...child, parent: section.link })),
  ])
})
const visibleItems = computed(() => {
  if (!props.sidebar) return items.value
  const section = active.value?.parent ?? active.value?.link
  return items.value.filter((item) => !item.parent || item.parent === section)
})
const normalizeHash = (hash = '') => {
  try { return decodeURIComponent(hash) } catch { return hash }
}
let headings = []
let frame = 0
let observer
let mounted = false

const updateActive = () => {
  frame = 0
  if (!headings.length) return
  const top = (document.querySelector('.navbar')?.getBoundingClientRect().bottom ?? 60) + 32
  let current = headings[0]
  for (const heading of headings) {
    if (heading.element.getBoundingClientRect().top <= top) current = heading
    else break
  }
  active.value = current.item
}
const scheduleUpdate = () => {
  if (!frame) frame = requestAnimationFrame(updateActive)
}
const refresh = () => {
  // 收起的小节也要参与定位，滚动到它的子标题时才能自动展开。
  headings = items.value.map((item) => ({
    item,
    element: document.getElementById(normalizeHash(item.link).slice(1)),
  })).filter((heading) => heading.element)
  scheduleUpdate()
}
const navigate = async (event, item) => {
  if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
  event.preventDefault()
  if (props.compact && outline.value) outline.value.open = false
  await router.push({ hash: item.link })
  active.value = item
}
if (props.sidebar) {
  const revealCurrentChapter = inject('revealCurrentChapter')
  watch(active, revealCurrentChapter, { flush: 'post' })
}
watch(() => route.path, async () => {
  if (!mounted) return
  if (props.compact && outline.value) outline.value.open = false
  await nextTick()
  refresh()
})
onMounted(() => {
  mounted = true
  refresh()
  window.addEventListener('scroll', scheduleUpdate, { passive: true })
  window.addEventListener('resize', refresh)
  observer = new MutationObserver(refresh)
  const content = document.querySelector('.reading-main')
  if (content) observer.observe(content, { childList: true, subtree: true })
})
onUnmounted(() => {
  mounted = false
  cancelAnimationFrame(frame)
  observer?.disconnect()
  window.removeEventListener('scroll', scheduleUpdate)
  window.removeEventListener('resize', refresh)
})
</script>
