import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { latestChatToRestore, shouldApplyLoadedConversation } from '../src/utils/chatRestore.ts'
import { isMealCardRequest } from '../src/utils/mealCardIntent.ts'

const mostRecent = [{id:'most-recent'}, {id:'older'}]
const blank = {
  selectedId:null, hasMessages:false, isSending:false,
  explicitlyStartedNew:false, hasDraft:false,
}

test('on a fresh visit, reopen latest persisted conversation', () => {
  assert.equal(latestChatToRestore(mostRecent, blank), 'most-recent')
  assert.equal(latestChatToRestore([], blank), null)
})

test('never override explicit new-chat, an existing selection, a draft or streaming reply', () => {
  for (const change of [
    { explicitlyStartedNew:true },
    { selectedId:'older' },
    { hasMessages:true },
    { hasDraft:true },
    { isSending:true },
  ]) assert.equal(latestChatToRestore(mostRecent, {...blank,...change}), null)
})

test('late automatic history response cannot override a new chat, a draft, a send or another selection', () => {
  assert.equal(shouldApplyLoadedConversation(mostRecent, 'most-recent', true, 7, 7, blank), true)
  assert.equal(shouldApplyLoadedConversation(mostRecent, 'most-recent', true, 7, 8, blank), false)
  assert.equal(shouldApplyLoadedConversation(mostRecent, 'most-recent', true, 7, 7, {...blank, explicitlyStartedNew:true}), false)
  assert.equal(shouldApplyLoadedConversation(mostRecent, 'most-recent', true, 7, 7, {...blank, hasDraft:true}), false)
  assert.equal(shouldApplyLoadedConversation(mostRecent, 'most-recent', true, 7, 7, {...blank, isSending:true}), false)
  assert.equal(shouldApplyLoadedConversation(mostRecent, 'most-recent', true, 7, 7, {...blank, selectedId:'older'}), false)
  assert.equal(shouldApplyLoadedConversation(mostRecent, 'older', false, 7, 7, blank), true)
  assert.equal(shouldApplyLoadedConversation(mostRecent, 'older', false, 7, 8, blank), false)
  const view = readFileSync(new URL('../src/views/ChatView.vue', import.meta.url), 'utf8')
  assert.match(view, /const requestId = \+\+activeSelectionRequest/)
  assert.match(view, /shouldApplyLoadedConversation\(/)
  assert.match(view, /if \(!canApply\) return/)
  assert.match(view, /\+\+activeSelectionRequest \/\/ A pending automatic history load/)
})

test('conversation API and usage API failures are handled independently', () => {
  const view = readFileSync(new URL('../src/views/ChatView.vue', import.meta.url), 'utf8')
  assert.match(view, /Promise\.allSettled\(\[pageConversations\(\), fetchUsage\(\)\]\)/)
  assert.match(view, /onMounted\(\(\) => \{ void refresh\(true\)/)
  assert.match(view, /historyLoadError/)
  const panel = readFileSync(new URL('../src/components/ai/ChatConversationPanel.vue', import.meta.url), 'utf8')
  assert.match(panel, /重试/)
  assert.match(view, /latestChatToRestore\(chats\.value/)
  assert.match(view, /@scroll\.passive="onMessagesScroll"/)
  assert.match(view, /跳到最新消息/)
})

test('mobile chat has definite constrained flex height for touch scrolling', () => {
  const css = readFileSync(new URL('../src/styles/main.css', import.meta.url), 'utf8')
  const section = css.slice(css.lastIndexOf('/* Dedicated immersive chat shell'))
  assert.match(section, /\.prp-shell-chat \{ position:fixed; inset:0; z-index:10/)
  assert.match(section, /height:var\(--prp-chat-viewport-height,100dvh\)/)
  assert.match(section, /\.prp-shell-chat \.prp-mobile-tabs \{ position:absolute; bottom:0/)
  assert.match(section, /\.prp-workspace-chat \{ display:flex; flex:1 1 auto; height:auto; min-height:0/)
  assert.match(section, /\.prp-page-chat \{ flex:1 1 auto; height:auto; min-height:0/)
  const view = readFileSync(new URL('../src/views/ChatView.vue', import.meta.url), 'utf8')
  assert.match(view, /\.prp-chat-messages\{flex:1;min-height:0;overflow-y:auto;-webkit-overflow-scrolling:touch/)
})

test('mobile inputs avoid involuntary focus zoom while allowing user pinch zoom', () => {
  const html = readFileSync(new URL('../index.html', import.meta.url), 'utf8')
  const css = readFileSync(new URL('../src/styles/main.css', import.meta.url), 'utf8')
  const chat = readFileSync(new URL('../src/views/ChatView.vue', import.meta.url), 'utf8')
  const boot = readFileSync(new URL('../src/main.ts', import.meta.url), 'utf8')
  assert.match(html, /name="viewport" content="[^"]*width=device-width[^"]*viewport-fit=cover/)
  assert.doesNotMatch(html, /(?:maximum-scale|minimum-scale|user-scalable)\s*=/)
  assert.doesNotMatch(css, /html\s*\{[^}]*touch-action\s*:\s*(?:none|pan-x|pan-y)/s)
  assert.match(css, /\.el-textarea__inner[\s\S]*?font-size: 16px !important/)
  assert.match(chat, /:deep\(\.chat-input \.el-textarea__inner\)\{font-size:16px\}/)
  assert.doesNotMatch(boot, /addEventListener\(['"]gesturestart['"]/)
})

test('mobile navigation follows keyboard visibility rather than textarea focus', () => {
  const css = readFileSync(new URL('../src/styles/main.css', import.meta.url), 'utf8')
  const layout = readFileSync(new URL('../src/layouts/AppLayout.vue', import.meta.url), 'utf8')
  assert.doesNotMatch(css, /:has\(\.chat-input textarea:focus\)/)
  assert.match(css, /\.prp-shell-chat\.prp-keyboard-open \.prp-mobile-tabs/)
  assert.match(layout, /window\.visualViewport\?\.addEventListener\('resize', updateKeyboardVisibility\)/)
  assert.match(layout, /@pointerdown="prepareMobileNavigation"/)
  assert.match(layout, /'prp-keyboard-open': activeMain === 'chat' && keyboardVisible/)
})

test('health recording keeps chat history and opens business form in an action dialog', () => {
  const chat = readFileSync(new URL('../src/views/ChatView.vue', import.meta.url), 'utf8')
  const card = readFileSync(new URL('../src/components/ai/WellnessChatCard.vue', import.meta.url), 'utf8')
  const ai = readFileSync(new URL('../src/api/ai.ts', import.meta.url), 'utf8')
  assert.doesNotMatch(chat, /wellnessRecorderVisible|<WellnessAiRecorder/)
  assert.match(chat, /prepareInlineDiet\(content/)
  assert.match(chat, /prepareInlineHealthDraft\(content, selectedId\.value, photo\)/)
  assert.match(chat, /<AiActionLink v-else-if="block\.type === 'wellness_draft'"/)
  assert.match(chat, /<AiActionDialog v-model="actionDialogVisible"/)
  const dialog = readFileSync(new URL('../src/components/ai/AiActionDialog.vue', import.meta.url), 'utf8')
  const link = readFileSync(new URL('../src/components/ai/AiActionLink.vue', import.meta.url), 'utf8')
  assert.match(dialog, /<WellnessChatCard v-if="state.status === 'PENDING'/)
  assert.match(dialog, /wellnessApi\.updateMealSnapshots\(item.id/)
  assert.match(dialog, /wellnessApi\.updateExercise\(item.id/)
  assert.match(dialog, /wellnessApi\.updateMetric\(item.id/)
  assert.match(link, /status === 'CONSUMED'/)
  assert.match(chat, /listMessageBlocks\(result\.conversationId\)/)
  assert.match(chat, /aria-label="添加食物照片"/)
  assert.match(card, /onMounted\(\(\) => \{ void load\(\) \}\)/)
  assert.match(card, /wellnessApi\.searchUsda\(item\.name\)/)
  assert.match(card, /wellnessApi\.importUsda\(selected\.fdcId, alias\)/)
  assert.match(card, /\/wellness\/ai\/drafts\/.*'\/confirm'/)
  assert.match(card, /:disabled="!canConfirm"/)
  assert.match(ai, /type: 'navigation' \| 'wellness_draft'/)
})

test('diet chat backend persists only authorized owner-scoped draft blocks', () => {
  const source = readFileSync(new URL('../../backend/src/main/java/com/matrix/prp/wellness/WellnessAiDraftController.java', import.meta.url), 'utf8')
  const service = readFileSync(new URL('../../backend/src/main/java/com/matrix/prp/wellness/WellnessAiDraftService.java', import.meta.url), 'utf8')
  const store = readFileSync(new URL('../../backend/src/main/java/com/matrix/prp/ai/JdbcAiStore.java', import.meta.url), 'utf8')
  assert.match(source, /!chat\.owns\(user,conversationId\)/)
  assert.match(source, /new AiStore\.MessageBlock\(assistant,"wellness_draft"/)
  assert.match(service, /WHERE id=\? AND user_id=\?/)
  assert.match(store, /"wellness_draft"\.equals\(block\.type\(\)\)/)
})

test('review regressions: explicit food intent, no stale photos, no POST repeat after history failure', () => {
  const chat = readFileSync(new URL('../src/views/ChatView.vue', import.meta.url), 'utf8')
  assert.match(chat, /const directFoodQuantity =/)
  assert.match(chat, /const healthWrite = !isWellnessReadQuery\(content\) && writeVerb && notTechnicalOrOther/)
  assert.match(chat, /if \(chatPhoto\.value && \(content\.length > 1500/)
  assert.match(chat, /const \[latest, blocks\] = await Promise\.allSettled\(/)
  assert.match(chat, /const localBlock: AiMessageBlock/)
  assert.match(chat, /ElMessage\.warning\('饮食草稿已保存/)
  const card = readFileSync(new URL('../src/components/ai/WellnessChatCard.vue', import.meta.url), 'utf8')
  const api = readFileSync(new URL('../src/api/wellness.ts', import.meta.url), 'utf8')
  assert.match(card, /await wellnessApi\.food\(item\.foodId\)/)
  assert.match(card, /calorieDensity\[i\] = Number\(food\.calories100g\)/)
  assert.match(card, /Number\.isFinite\(calorieDensity\[i\]\)/)
  assert.match(api, /food: \(id: number\) => get<Food>/)
})

test('inline meal capture permits per-event calories without adding a food to USDA/catalog', () => {
  const card = readFileSync(new URL('../src/components/ai/WellnessChatCard.vue', import.meta.url), 'utf8')
  const service = readFileSync(new URL('../../backend/src/main/java/com/matrix/prp/wellness/WellnessService.java', import.meta.url), 'utf8')
  const drafts = readFileSync(new URL('../../backend/src/main/java/com/matrix/prp/wellness/WellnessAiDraftService.java', import.meta.url), 'utf8')
  assert.match(card, /本次自定义热量（不入食品库）/)
  assert.match(card, /v-model\.number="item\.manualCalories"/)
  assert.match(card, /Server owns template lookup; custom snapshots never use the standard food catalog/)
  assert.match(card, /manualCalories: Number\(item\.manualCalories\)/)
  assert.match(drafts, /applyUserCalorieEstimate\(verified,input\)/)
  assert.match(drafts, /case "meal\.create"[\s\S]*?wellness\.addAiMeal/)
  assert.match(service, /public Meal addAiMeal\(/)
  assert.match(service, /VALUES \(\?,NULL,\?,\?,\?,\?,\?,\?,\?\)/)
  assert.match(service, /item\.calories\(\),null,null,null/)
})

test('frequent dish estimates are separate from nutrition reference, with one-step opt-in confirmation', () => {
  const card = readFileSync(new URL('../src/components/ai/WellnessChatCard.vue', import.meta.url), 'utf8')
  const manager = readFileSync(new URL('../src/components/wellness/PersonalDishManager.vue', import.meta.url), 'utf8')
  const backend = readFileSync(new URL('../../backend/src/main/java/com/matrix/prp/wellness/WellnessAiDraftService.java', import.meta.url), 'utf8')
  const migration = readFileSync(new URL('../../backend/src/main/resources/db/migration/V17__wellness_personal_dish_templates.sql', import.meta.url), 'utf8')
  assert.match(card, /同时保存到「我的常吃餐品」/)
  assert.match(card, /wellnessApi\.dishes\(/)
  assert.match(card, /usePersonalDish\(/)
  assert.match(card, /引用个人常吃餐品/)
  assert.match(backend, /wellness\.saveDishTemplate\(/)
  assert.match(backend, /wellness\.ownedDishTemplate\(/)
  assert.match(manager, /wellnessApi\.deleteDish\(/)
  assert.match(migration, /prp_wellness_dish_templates/)
  assert.match(migration, /calories_per_serving/)
  assert.match(migration, /MODIFY protein_g DECIMAL\(10,2\) NULL/)
})


test('diet drafts use long per-write timeouts and verify uncertain saves before allowing retry', () => {
  const card = readFileSync(new URL('../src/components/ai/WellnessChatCard.vue', import.meta.url), 'utf8')
  const api = readFileSync(new URL('../src/api/client.ts', import.meta.url), 'utf8')
  assert.match(api, /timeout: 8000/)
  assert.match(card, /const WRITE_TIMEOUT_MS = 45000/)
  assert.match(card, /apiClient\.patch\([^\n]*corrected, \{ timeout: WRITE_TIMEOUT_MS \}\)/)
  assert.match(card, /'\/confirm',[\s\S]*?\{\}, \{ timeout: WRITE_TIMEOUT_MS \}\)/)
  assert.match(card, /async function refreshSaveOutcome\(/)
  assert.match(card, /freshStatus === 'CONSUMED'\) markSaved\(\)/)
  assert.match(card, /async function handleWriteError\(/)
  assert.match(card, /responseStatus === 408/)
  assert.match(card, /responseStatus >= 500/)
  assert.match(card, /if \(ambiguous \|\| responseStatus === 409\)/)
  assert.match(card, /if \(ambiguous\) \{[\s\S]*?saveOutcomeUnknown\.value = true/)
  assert.match(card, /saveOutcomeUnknown\.value = true/)
  assert.match(card, /const canConfirm = computed\(\(\) => !loading\.value && !saving\.value && !saveOutcomeUnknown\.value/)
  assert.match(card, /检查保存状态（防止重复记录）/)
})

test('diet draft fields fit narrow iPhone widths and display grams inline with the input', () => {
  const card = readFileSync(new URL('../src/components/ai/WellnessChatCard.vue', import.meta.url), 'utf8')
  assert.match(card, /@media\(max-width:600px\)/)
  assert.match(card, /\.health-chat-row\{grid-template-columns:minmax\(0,1fr\)/)
  assert.match(card, /\.health-chat-card input:not\(\[type="checkbox"\]\)/)
  assert.match(card, /\.health-chat-card select\{[\s\S]*?height:44px/)
  assert.match(card, /class="health-chat-number-unit"/)
  assert.match(card, /class="health-chat-unit">g<\/span>/)
  assert.match(card, /\.health-chat-card\{max-width:100%;gap:12px/)
  assert.doesNotMatch(card, /<\/input> g<\/label>/)
})


test('health confirmations use the persisted conversation draft instead of model-generated success text', () => {
  const chat = readFileSync(new URL('../src/views/ChatView.vue', import.meta.url), 'utf8')
  const api = readFileSync(new URL('../src/api/ai.ts', import.meta.url), 'utf8')
  const ctrl = readFileSync(new URL('../../backend/src/main/java/com/matrix/prp/wellness/WellnessAiDraftController.java', import.meta.url), 'utf8')
  const persona = readFileSync(new URL('../../backend/src/main/java/com/matrix/prp/ai/AiPersona.java', import.meta.url), 'utf8')
  assert.match(chat, /explicitConfirm\.test\(content\)/)
  assert.match(chat, /confirmPendingHealthDraft\(conversation, content\)/)
  assert.match(chat, /hasHealthCard/)
  assert.match(chat, /(?:录人)/)
  assert.match(api, /'\/wellness\/ai\/chat\/confirm-pending'/)
  assert.match(ctrl, /service\.confirm\(selected\.draft\(\)\.draftId\(\)\)/)
  assert.match(ctrl, /if\(pending\.size\(\)>1\)/)
  assert.match(ctrl, /ALREADY_SAVED/)
  assert.match(persona, /不得仅凭用户回复“确认保存”/)
})
test('one nutrition preview supports multi-meal all-or-nothing atomic confirmation', () => {
  const card = readFileSync(new URL('../src/components/ai/WellnessChatCard.vue', import.meta.url), 'utf8')
  const service = readFileSync(new URL('../../backend/src/main/java/com/matrix/prp/wellness/WellnessAiDraftService.java', import.meta.url), 'utf8')
  assert.match(card, /draft\.action === 'meal\.create_batch'/)
  assert.match(card, /multiMeals/)
  assert.match(card, /@click="confirmMulti"/)
  assert.match(service, /public Preview prepareBatch\(/)
  assert.match(service, /case "meal\.create_batch" ->/)
  assert.match(service, /SELECT id FROM prp_users WHERE id=\? FOR UPDATE/)
  assert.match(service, /目标日期已有相同餐次/)
  assert.match(service, /status='CONSUMED'/)
})


test('chat meal follow-ups create an owner-scoped editable card rather than a plain assistant claim', () => {
  const view = readFileSync(new URL('../src/views/ChatView.vue', import.meta.url), 'utf8')
  const controller = readFileSync(new URL('../../backend/src/main/java/com/matrix/prp/wellness/WellnessAiDraftController.java', import.meta.url), 'utf8')
  const service = readFileSync(new URL('../../backend/src/main/java/com/matrix/prp/wellness/WellnessAiDraftService.java', import.meta.url), 'utf8')
  const card = readFileSync(new URL('../src/components/ai/WellnessChatCard.vue', import.meta.url), 'utf8')
  assert.match(view, /const contextualMealCard =/)
  assert.match(view, /isMealCardRequest\(content, hasRecentMeal\)/)
  assert.match(view, /healthWrite \|\| contextualMealCard \|\| chatPhoto/)
  assert.match(controller, /chat\.messages\(user,conversationId,null,80\),text/)
  assert.match(service, /public Preview prepareConversationMeal\(/)
  assert.match(service, /"meal\.create",serialize\(payload\)/)
  assert.match(card, /draft\.modelUsed === 'conversation\/estimate-preview'/)
  // The contextual banner must precede the status/action v-if chain;
  // putting it after the CONSUMED v-if turns the editor into an unreachable v-else.
  const notice = card.indexOf('draft.modelUsed ===')
  const consumed = card.indexOf('status === \'CONSUMED\'', card.indexOf('<template>'))
  assert.ok(notice > 0 && consumed > notice)
  assert.match(card, /请确认或修改后再保存/)
})

test('fixed iOS chat viewport never allows body scroll to detach the composer from tab bar', () => {
  const css = readFileSync(new URL('../src/styles/main.css', import.meta.url), 'utf8')
  const layout = readFileSync(new URL('../src/layouts/AppLayout.vue', import.meta.url), 'utf8')
  const chat = readFileSync(new URL('../src/views/ChatView.vue', import.meta.url), 'utf8')
  assert.match(css, /\.prp-shell-chat \{ position:fixed; inset:0/)
  assert.match(css, /\.prp-shell-chat \.prp-mobile-tabs \{ position:absolute; bottom:0/)
  assert.match(layout, /chatViewportHeight\.value = keyboardVisible\.value && viewport/)
  assert.match(layout, /'--prp-chat-viewport-height': chatViewportHeight/)
  assert.match(chat, /\.chat-message-content\{flex:1 1 0;min-width:0/)
  assert.match(chat, /markdown-table-wrap\)\{max-width:100%;width:100%;overflow-x:auto/)
})


test('real multi-turn user card request is routed to the health draft editor', () => {
  assert.equal(isMealCardRequest('帮我创建一下卡片我录入今天的晚餐', true), true)
  assert.equal(isMealCardRequest('帮我创建一下卡片我录入今天的晚餐', false), true)
  assert.equal(isMealCardRequest('生成一下卡片我自己录入', true), true)
  assert.equal(isMealCardRequest('你帮我导入', true), true)
  assert.equal(isMealCardRequest('你帮我导入一下', true), true)
  assert.equal(isMealCardRequest('你帮我导入', false), false)
  assert.equal(isMealCardRequest('请把这餐导入健康中心', true), true)
  assert.equal(isMealCardRequest('怎么导入 Excel 数据', true), false)
  assert.equal(isMealCardRequest('你帮我导入会议记录', true), false)
  assert.equal(isMealCardRequest('帮我录入一下', true), true)
  assert.equal(isMealCardRequest('帮我录入一下', false), false)
  assert.equal(isMealCardRequest('帮我记录系统日志', true), false)
  assert.equal(isMealCardRequest('给我生成一下晚餐健康记录', false), true)
  assert.equal(isMealCardRequest('怎么设计健康记录卡片组件', true), false)
  assert.equal(isMealCardRequest('帮我记录一条系统日志', true), false)
  assert.equal(isMealCardRequest('生成一下卡片', false), false)
  const controller = readFileSync(new URL('../../backend/src/main/java/com/matrix/prp/wellness/WellnessAiDraftController.java', import.meta.url), 'utf8')
  assert.match(controller, /WellnessChatMealRequest\.isContextualFollowup\(text\)/)
  assert.match(controller, /draft=service\.prepareConversationMeal\(/)
  assert.match(controller, /if\(draft==null\) draft=service\.prepare\(text,image\)/)
  const service = readFileSync(new URL('../../backend/src/main/java/com/matrix/prp/wellness/WellnessAiDraftService.java', import.meta.url), 'utf8')
  assert.match(service, /未识别到有效食物明细/)
})


test('chat distinguishes PRP monthly quota from external provider HTTP 429', () => {
  const chat = readFileSync(new URL('../src/views/ChatView.vue', import.meta.url), 'utf8')
  const backend = readFileSync(new URL('../../backend/src/main/java/com/matrix/prp/ai/AiService.java', import.meta.url), 'utf8')
  assert.match(chat, /data\.quotaSource === 'provider'/)
  assert.match(chat, /服务商返回 HTTP 429/)
  assert.match(chat, /PRP 本月 AI 调用配额已用完/)
  assert.match(backend, /"quotaSource", quotaSource/)
  assert.match(backend, /static String quotaSource\(Exception error\)/)
})


test('desktop sidebar and mobile drawer share one conversation panel', () => {
  const view = readFileSync(new URL('../src/views/ChatView.vue', import.meta.url), 'utf8')
  const panel = readFileSync(new URL('../src/components/ai/ChatConversationPanel.vue', import.meta.url), 'utf8')
  assert.match(view, /class="chat-desktop-sidebar"/)
  assert.match(view, /<ChatConversationPanel :conversations="conversations"/)
  assert.match(view, /<ChatConversationPanel mobile/)
  assert.match(view, /\.chat-desktop-sidebar\{display:none\}/)
  assert.match(view, /@remove="deleteSelectedConversation"/)
  assert.match(view, /@rename="renameSelectedConversation"/)
  assert.match(panel, /今天/)
  assert.match(panel, /昨天/)
  assert.match(panel, /加载更多会话/)
  assert.match(panel, /chat.updatedAt \+ 'Z'/)
  assert.match(panel, /new Date\(utcTime\)/)
  assert.match(panel, /:disabled="busy"/)
})

test('conversation management handles reset, cursor paging, rename and confirmed delete', () => {
  const chat = readFileSync(new URL('../src/views/ChatView.vue', import.meta.url), 'utf8')
  const api = readFileSync(new URL('../src/api/ai.ts', import.meta.url), 'utf8')
  assert.match(api, /'\/ai\/conversations\/page'/)
  assert.match(api, /export async function renameConversation\(/)
  assert.match(api, /export async function deleteConversation\(/)
  assert.match(chat, /await ElMessageBox\.confirm\(/)
  assert.match(chat, /await deleteConversation\(item\.id\)/)
  assert.match(chat, /if \(selectedId\.value === item\.id\) newChat\(\)/)
  assert.match(chat, /input\.value = ''/)
  assert.match(chat, /selectedScopes\.value = \[\]/)
  assert.match(chat, /preview\.value = null/)
  assert.match(chat, /chatPhoto\.value = null/)
  assert.match(chat, /\+\+activeSelectionRequest/)
})

test('AI and manual meal editors support thirty items and pending card additions', () => {
  const card = readFileSync(new URL('../src/components/ai/WellnessChatCard.vue', import.meta.url), 'utf8')
  const dialog = readFileSync(new URL('../src/components/ai/AiActionDialog.vue', import.meta.url), 'utf8')
  const wellness = readFileSync(new URL('../src/views/WellnessView.vue', import.meta.url), 'utf8')
  assert.match(card, /meal\.items\.length <= 30/)
  assert.match(card, /function addFoodItem\(/)
  assert.match(card, /function removeFoodItem\(/)
  assert.match(card, /@click="addFoodItem"/)
  assert.match(card, /@click="removeFoodItem\(i\)"/)
  assert.match(card, /foodLoadingErrors, suggestedDishes, originalCalories/)
  assert.match(card, /items\.length \}\} \/ 30/)
  assert.match(dialog, /meal\.items\.length < 30/)
  assert.match(wellness, /draftItems\.value\.length > 30/)
})


test('mobile visual viewport distinguishes pinch zoom from actual keyboard occlusion', async () => {
  const { isMobileKeyboardVisible } = await import('../src/utils/mobileViewport.ts')
  // A virtual keyboard reduces viewport space even when zoom is 100%.
  assert.equal(isMobileKeyboardVisible(844, { height: 520, offsetTop: 0, scale: 1 }), true)
  // Address-bar resizing and the unoccluded viewport are not a keyboard.
  assert.equal(isMobileKeyboardVisible(844, { height: 755, offsetTop: 0, scale: 1 }), false)
  assert.equal(isMobileKeyboardVisible(844, { height: 844, offsetTop: 0, scale: 1 }), false)
  // 200% pinch zoom halves the visual height but must not hide bottom tabs.
  assert.equal(isMobileKeyboardVisible(844, { height: 422, offsetTop: 0, scale: 2 }), false)
  assert.equal(isMobileKeyboardVisible(844, { height: 380, offsetTop: 30, scale: 2 }), false)
  // A genuine keyboard while zoomed still occupies additional physical pixels.
  assert.equal(isMobileKeyboardVisible(844, { height: 265, offsetTop: 20, scale: 2 }), true)
  // Panning changes the viewport offset, not keyboard occlusion.
  assert.equal(isMobileKeyboardVisible(844, { height: 265, offsetTop: 100, scale: 2 }), true)
  assert.equal(isMobileKeyboardVisible(844, { height: 265, offsetTop: 150, scale: 2 }), true)
  // Closing the keyboard restores zoom-normalized height even when panned.
  assert.equal(isMobileKeyboardVisible(844, { height: 422, offsetTop: 100, scale: 2 }), false)
  assert.equal(isMobileKeyboardVisible(844, null), false)
})


test('chat authentication transitions erase owner messages and reject delayed old-account responses', () => {
  const view = readFileSync(new URL('../src/views/ChatView.vue', import.meta.url), 'utf8')
  const section = view.slice(view.indexOf('watch(() => auth.token,'), view.indexOf('const streamError = ref('))
  assert.match(section, /\+\+chatAuthGeneration/)
  assert.match(section, /controller\?\.abort\(\)/)
  assert.match(section, /\+\+activeSelectionRequest/)
  for (const field of ['selectedId.value = null', 'messages.value = []', 'blocksByMessage.value = {}',
    'conversations.value = []', 'selectedScopes.value = []', 'preview.value = null',
    'usage.value = null', 'settings.value = null', 'chatPhoto.value = null',
    'photoReviewCanceled()', 'actionDialogVisible.value = false', 'activeActionId.value = null',
    'previewing.value = false', 'confirming.value = false']) {
    assert.ok(section.includes(field), `missing auth boundary cleanup: ${field}`)
  }
  for (const fn of ['loadSettings', 'refresh', 'loadMoreConversations', 'select', 'loadOlder',
    'prepareInlineDiet', 'confirmPreviousHealthDraft', 'send', 'showPreview', 'confirmShare']) {
    const start = view.indexOf(`async function ${fn}(`)
    assert.ok(start >= 0, `missing ${fn}`)
    const tail = view.slice(start, start + 4500)
    assert.match(tail, /chatAuthGeneration/, `${fn} must enforce owner-epoch validity`)
  }
  assert.match(view, /if \(generation !== chatAuthGeneration\) return/)
})

test('chat photo review cannot survive an account or conversation boundary', () => {
  const view = readFileSync(new URL('../src/views/ChatView.vue', import.meta.url), 'utf8')
  const cancel = view.slice(view.indexOf('function photoReviewCanceled('), view.indexOf('async function prepareInlineDiet('))
  for (const reset of ['++photoSelectionVersion.value', 'photoReviewOwnerToken = null',
    'photoSource.value = null', 'photoPrivacyOpen.value = false', 'preparingPhoto.value = false']) {
    assert.ok(cancel.includes(reset), `missing photo cleanup: ${reset}`)
  }
  for (const [start, end] of [['async function select(', 'async function loadOlder('],
    ['function newChat(', 'function invalidatePreview(']]) {
    assert.ok(view.slice(view.indexOf(start), view.indexOf(end)).includes('photoReviewCanceled()'))
  }
  const prepared = view.slice(view.indexOf('function photoPrepared('), view.indexOf('function photoReviewCanceled('))
  assert.match(prepared, /reviewId !== photoSelectionVersion\.value/)
  assert.match(prepared, /photoReviewOwnerToken !== auth\.token/)
  assert.ok(prepared.indexOf('return') < prepared.indexOf('chatPhoto.value = redacted'))
  assert.match(view, /:review-id="photoSelectionVersion"/)
  assert.match(view, /:key="photoSelectionVersion"/)
  const editor = readFileSync(new URL('../src/components/wellness/MealPhotoPrivacyEditor.vue', import.meta.url), 'utf8')
  assert.match(editor, /const reviewId = props\.reviewId/)
  assert.match(editor, /token === revision && reviewId === props\.reviewId/)
})

test('context sharing invalidates outstanding responses on same-account draft, conversation and cancellation boundaries', () => {
  const view = readFileSync(new URL('../src/views/ChatView.vue', import.meta.url), 'utf8')
  const reset = view.slice(view.indexOf('function invalidatePreview('), view.indexOf('function removeScope('))
  for (const field of ['++contextReviewGeneration', 'preview.value = null', 'previewVisible.value = false',
    'previewing.value = false', 'confirming.value = false']) assert.ok(reset.includes(field), field)
  assert.match(view, /watch\(\[input, selectedId, selectedScopes, provider, model, chatPhoto, photoSelectionVersion\],[\s\S]*?flush: 'sync'/)
  for (const [start, end] of [['async function select(', 'async function loadOlder('],
    ['function newChat(', 'function invalidatePreview(']]) {
    assert.ok(view.slice(view.indexOf(start), view.indexOf(end)).includes('invalidatePreview()'))
  }
  assert.match(view, /:before-close="cancelContextDialog"/)
  assert.match(view, /@click="invalidatePreview">取消/)
  for (const [start, end] of [['async function showPreview(', 'async function confirmShare('],
    ['async function confirmShare(', 'function copy(']]) {
    const body = view.slice(view.indexOf(start), view.indexOf(end))
    assert.match(body, /ticket === contextReviewGeneration/)
    assert.match(body, /generation === chatAuthGeneration/)
    assert.match(body, /ownerToken === auth.token/)
    assert.match(body, /if \(current\(\)\)/)
  }
  const confirm = view.slice(view.indexOf('async function confirmShare('), view.indexOf('function copy('))
  assert.ok(confirm.indexOf('if (!current()') < confirm.indexOf('await send(approved.contextToken)'))
  assert.match(confirm, /preview.value !== review/)
  assert.match(confirm, /sameContextScopes\(approved.scopes\)/)
})


test('context approval displays the server-bound provider and credential class, rejecting stale model settings', () => {
  const view = readFileSync(new URL('../src/views/ChatView.vue', import.meta.url), 'utf8')
  const api = readFileSync(new URL('../src/api/ai.ts', import.meta.url), 'utf8')
  const show = view.slice(view.indexOf('async function showPreview('), view.indexOf('async function confirmShare('))
  assert.match(show, /review\.provider !== provider\.value \|\| review\.model !== model\.value/)
  assert.match(show, /typeof review\.personalKey !== 'boolean'/)
  assert.ok(show.indexOf('review.provider !== provider.value') < show.indexOf('preview.value = review'))
  const dialog = view.slice(view.indexOf('title="确认本次共享的数据"'), view.indexOf('title="确认本次共享的数据"') + 1800)
  assert.match(dialog, /preview\.provider.*preview\.model/)
  assert.match(dialog, /preview\.personalKey/)
  assert.doesNotMatch(dialog, /currentProviderName/)
  assert.match(api, /interface AiContextPreview \{[\s\S]*?provider: string[\s\S]*?model: string[\s\S]*?personalKey: boolean/)
})
