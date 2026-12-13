package ir.radvin.fbicontrol

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.launch
import androidx.compose.runtime.rememberCoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.TimeUnit

private val Bg = Color(0xFF080B14)
private val SurfaceDark = Color(0xFF111827)
private val Purple = Color(0xFF8B5CF6)
private val TextMain = Color(0xFFF4F4F5)
private val Muted = Color(0xFF9CA3AF)

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent { FBIControlApp() }
    }
}

private data class GroupItem(val id: String, val name: String, val members: Int = 0, val messages: Long = 0)
private data class RankItem(val id: String, val name: String, val avatar: String, val score: Long, val group: String)

private class MobileApi {
    private val http = OkHttpClient.Builder()
        .connectTimeout(12, TimeUnit.SECONDS).readTimeout(20, TimeUnit.SECONDS).build()
    private val jsonType = "application/json; charset=utf-8".toMediaType()

    suspend fun post(base: String, path: String, payload: JSONObject, token: String? = null): JSONObject =
        withContext(Dispatchers.IO) {
            val builder = Request.Builder().url(base.trimEnd('/') + path)
                .post(payload.toString().toRequestBody(jsonType))
                .header("Accept", "application/json")
            if (!token.isNullOrBlank()) builder.header("Authorization", "Bearer $token")
            http.newCall(builder.build()).execute().use { response ->
                val body = response.body?.string().orEmpty()
                if (!response.isSuccessful) throw IOException("HTTP ${response.code}: ${body.take(220)}")
                JSONObject(body)
            }
        }

    suspend fun get(base: String, path: String, token: String): JSONObject =
        withContext(Dispatchers.IO) {
            val request = Request.Builder().url(base.trimEnd('/') + path)
                .header("Accept", "application/json")
                .header("Authorization", "Bearer $token").get().build()
            http.newCall(request).execute().use { response ->
                val body = response.body?.string().orEmpty()
                if (!response.isSuccessful) throw IOException("HTTP ${response.code}: ${body.take(220)}")
                JSONObject(body)
            }
        }
}

@Composable
private fun FBIControlApp() {
    val api = remember { MobileApi() }
    var server by remember { mutableStateOf("https://YOUR-RAILWAY-DOMAIN") }
    var code by remember { mutableStateOf("") }
    var token by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    var tab by remember { mutableStateOf("home") }
    var groups by remember { mutableStateOf(listOf<GroupItem>()) }
    var ranks by remember { mutableStateOf(listOf<RankItem>()) }
    var chatterRanks by remember { mutableStateOf(listOf<RankItem>()) }
    var groupRanks by remember { mutableStateOf(listOf<RankItem>()) }
    var selected by remember { mutableStateOf<GroupItem?>(null) }
    var showAdd by remember { mutableStateOf(false) }
    var newGroupId by remember { mutableStateOf("") }
    var groupDetails by remember { mutableStateOf(JSONObject()) }
    var scope = rememberCoroutineScope()

    suspend fun refresh() {
        val t = token ?: return
        try {
            val data = api.get(server, "/api/mobile/dashboard", t)
            val groupArray = data.optJSONArray("groups") ?: JSONArray()
            groups = (0 until groupArray.length()).mapNotNull { i ->
                val g = groupArray.optJSONObject(i) ?: return@mapNotNull null
                GroupItem(g.optString("id"), g.optString("name", "گروه"), g.optInt("members"), g.optLong("messages"))
            }
            fun parseRanks(key: String): List<RankItem> {
                val arr = data.optJSONArray(key) ?: JSONArray()
                return (0 until arr.length()).mapNotNull { i ->
                    val item = arr.optJSONObject(i) ?: return@mapNotNull null
                    RankItem(item.optString("id"), item.optString("name"), item.optString("avatar"), item.optLong("score", item.optLong("messages")), item.optString("group"))
                }
            }
            ranks = parseRanks("leaderboard")
            chatterRanks = parseRanks("top_chatters")
            groupRanks = parseRanks("group_leaderboard").map { it.copy(group = "پیام‌ها: " + it.score) }
            error = ""
        } catch (e: Exception) { error = e.message ?: "خطا در دریافت اطلاعات" }
    }

    MaterialTheme(colorScheme = darkColorScheme(
        primary = Purple, background = Bg, surface = SurfaceDark,
        onBackground = TextMain, onSurface = TextMain
    )) {
        Surface(Modifier.fillMaxSize(), color = Bg) {
            if (token == null) {
                LoginScreen(server, { server = it }, code, { code = it }, busy, error,
                    onLogin = {
                        scope.launch {
                            busy = true; error = ""
                            try {
                                val result = api.post(server, "/api/mobile/auth/verify", JSONObject().put("code", code))
                                token = result.getString("token")
                                code = ""
                                refresh()
                            } catch (e: Exception) { error = e.message ?: "ورود ناموفق بود" }
                            busy = false
                        }
                    })
            } else if (selected != null) {
                GroupScreen(
                    group = selected!!, details = groupDetails, error = error,
                    onBack = { selected = null },
                    onRefresh = {
                        scope.launch {
                            busy = true
                            try { groupDetails = api.get(server, "/api/mobile/groups/${selected!!.id}", token!!) }
                            catch (e: Exception) { error = e.message ?: "خطا" }
                            busy = false
                        }
                    },
                    onToggleLock = { lock, enabled ->
                        scope.launch {
                            busy = true
                            try {
                                api.post(server, "/api/mobile/groups/${selected!!.id}/locks",
                                    JSONObject().put("lock", lock).put("enabled", enabled), token)
                                groupDetails = api.get(server, "/api/mobile/groups/${selected!!.id}", token!!)
                                error = ""
                            } catch (e: Exception) { error = e.message ?: "ذخیره انجام نشد" }
                            busy = false
                        }
                    },
                    onCommand = { action, value ->
                        scope.launch {
                            busy = true
                            try {
                                api.post(server, "/api/mobile/groups/${selected!!.id}/manage",
                                    JSONObject().put("action", action).put("value", value), token)
                                groupDetails = api.get(server, "/api/mobile/groups/${selected!!.id}", token!!)
                                error = ""
                            } catch (e: Exception) { error = e.message ?: "عملیات انجام نشد" }
                            busy = false
                        }
                    }
                )
            } else {
                MainDashboard(
                    tab = tab, onTab = { tab = it }, groups = groups, ranks = ranks, chatterRanks = chatterRanks, groupRanks = groupRanks,
                    busy = busy, error = error,
                    onRefresh = { scope.launch { busy = true; refresh(); busy = false } },
                    onGroup = { group ->
                        selected = group
                        scope.launch {
                            busy = true
                            try { groupDetails = api.get(server, "/api/mobile/groups/${group.id}", token!!) }
                            catch (e: Exception) { error = e.message ?: "خطا" }
                            busy = false
                        }
                    },
                    onAdd = { showAdd = true },
                    onAddSubmit = { id ->
                        scope.launch {
                            busy = true
                            try {
                                api.post(server, "/api/mobile/groups", JSONObject().put("group_id", id), token)
                                newGroupId = ""
                                showAdd = false
                                refresh()
                                error = ""
                            } catch (e: Exception) {
                                error = e.message ?: "افزودن گروه انجام نشد"
                            } finally {
                                busy = false
                            }
                        }
                    },
                    onLogout = { scope.launch { try { api.post(server, "/api/mobile/auth/logout", JSONObject(), token) } catch (_: Exception) { }; token = null; groups = emptyList(); ranks = emptyList(); chatterRanks = emptyList(); groupRanks = emptyList() } }
                )
            }
            if (showAdd) {
                AlertDialog(
                    onDismissRequest = { showAdd = false },
                    title = { Text("افزودن گروه") },
                    text = { OutlinedTextField(newGroupId, { newGroupId = it }, label = { Text("کد / شناسه گروه") }, singleLine = true) },
                    confirmButton = { TextButton(onClick = { if (newGroupId.isNotBlank()) scope.launch { busy = true; try { api.post(server, "/api/mobile/groups", JSONObject().put("group_id", newGroupId), token); newGroupId = ""; showAdd = false; refresh() } catch (e: Exception) { error = e.message ?: "افزودن گروه انجام نشد" }; busy = false } }) { Text("افزودن") } },
                    dismissButton = { TextButton(onClick = { showAdd = false }) { Text("انصراف") } },
                    containerColor = SurfaceDark
                )
            }
        }
    }
}

@Composable
private fun LoginScreen(
    server: String, onServer: (String) -> Unit, code: String, onCode: (String) -> Unit,
    busy: Boolean, error: String, onLogin: () -> Unit
) {
    var localBusy by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxSize().padding(24.dp), verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally) {
        Image(painter = painterResource(R.drawable.fbi_logo), contentDescription = "FBI CONTROL logo",
            modifier = Modifier.size(132.dp), contentScale = ContentScale.Fit)
        Text("FBI", color = Purple, fontSize = 42.sp, fontWeight = FontWeight.Black)
        Text("CONTROL", color = TextMain, fontSize = 28.sp, fontWeight = FontWeight.Bold)
        Text("پنل مدیریت امن بات", color = Muted, modifier = Modifier.padding(top = 6.dp, bottom = 28.dp))
        Card(colors = CardDefaults.cardColors(containerColor = SurfaceDark), shape = RoundedCornerShape(22.dp)) {
            Column(Modifier.padding(20.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
                Text("ورود مالک", fontSize = 20.sp, fontWeight = FontWeight.Bold)
                OutlinedTextField(server, onServer, label = { Text("آدرس سرور HTTPS") }, singleLine = true, modifier = Modifier.fillMaxWidth())
                OutlinedTextField(code, onCode, label = { Text("کد یک‌بارمصرف دریافتی از بات") },
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword),
                    singleLine = true, modifier = Modifier.fillMaxWidth())
                if (error.isNotBlank()) Text(error, color = Color(0xFFF87171), fontSize = 12.sp)
                Button(onClick = onLogin, enabled = !busy && code.length >= 4 && server.startsWith("https://"),
                    modifier = Modifier.fillMaxWidth().height(50.dp)) {
                    if (busy) CircularProgressIndicator(Modifier.size(20.dp), color = Color.White)
                    else Text("ورود به پنل")
                }
                Text("ابتدا در پیوی بات دستور «کد اپ» را بفرست.", color = Muted, fontSize = 12.sp)
            }
        }
    }
}

@Composable
private fun MainDashboard(
    tab: String, onTab: (String) -> Unit, groups: List<GroupItem>, ranks: List<RankItem>, chatterRanks: List<RankItem>, groupRanks: List<RankItem>,
    busy: Boolean, error: String, onRefresh: () -> Unit, onGroup: (GroupItem) -> Unit,
    onAdd: () -> Unit, onAddSubmit: (String) -> Unit, onLogout: () -> Unit
) {
    Column(Modifier.fillMaxSize()) {
        Row(Modifier.fillMaxWidth().padding(18.dp), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Image(painter = painterResource(R.drawable.fbi_logo), contentDescription = "FBI CONTROL logo",
                    modifier = Modifier.size(46.dp), contentScale = ContentScale.Fit)
                Column(Modifier.padding(start = 10.dp)) { Text("FBI CONTROL", color = Purple, fontWeight = FontWeight.Black, fontSize = 22.sp); Text("مدیریت هوشمند گروه‌ها", color = Muted, fontSize = 12.sp) }
            }
            Row { IconButton(onClick = onRefresh) { Icon(Icons.Default.Refresh, null, tint = TextMain) }; IconButton(onClick = onLogout) { Icon(Icons.Default.Logout, null, tint = TextMain) } }
        }
        if (error.isNotBlank()) Text(error, color = Color(0xFFF87171), modifier = Modifier.padding(horizontal = 18.dp))
        Row(Modifier.padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            StatCard("گروه‌های من", groups.size.toString(), Modifier.weight(1f))
            StatCard("رتبه‌بندی", ranks.size.toString(), Modifier.weight(1f))
        }
        Row(Modifier.fillMaxWidth().padding(16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(tab == "groups", { onTab("groups") }, label = { Text("گروه‌ها") })
            FilterChip(tab == "points", { onTab("points") }, label = { Text("امتیازها") })
            FilterChip(tab == "chatters", { onTab("chatters") }, label = { Text("پرحرف‌ها") })
            FilterChip(tab == "busy_groups", { onTab("busy_groups") }, label = { Text("گروه‌ها") })
            FilterChip(tab == "home", { onTab("home") }, label = { Text("خانه") })
        }
        when (tab) {
            "points" -> Leaderboard(ranks)
            "chatters" -> Leaderboard(chatterRanks)
            "busy_groups" -> Leaderboard(groupRanks)
            "groups" -> {
                Row(Modifier.fillMaxWidth().padding(horizontal = 18.dp), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                    Text("گروه‌های تحت مالکیت", fontWeight = FontWeight.Bold)
                    FilledTonalButton(onClick = onAdd) { Icon(Icons.Default.Add, null); Text("افزودن") }
                }
                LazyColumn(contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    items(groups) { GroupCard(it, onGroup) }
                }
            }
            else -> {
                Column(Modifier.fillMaxWidth().padding(18.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
                    Text("دسترسی سریع", fontWeight = FontWeight.Bold, fontSize = 18.sp)
                    ActionTile("مدیریت گروه‌ها", "قفل‌ها، بن‌ها، ادمین‌ها و سخنگو", Icons.Default.Groups) { onTab("groups") }
                    ActionTile("لیدربورد امتیازها", "امتیاز کاربران، پرحرف‌ترین‌ها و گروه‌های شلوغ", Icons.Default.Leaderboard) { onTab("points") }
                    ActionTile("افزودن گروه", "ثبت شناسه گروه تحت مالکیت", Icons.Default.AddCircle) { onAdd() }
                }
            }
        }
    }
}

@Composable
private fun GroupScreen(
    group: GroupItem, details: JSONObject, error: String, onBack: () -> Unit, onRefresh: () -> Unit,
    onToggleLock: (String, Boolean) -> Unit, onCommand: (String, String) -> Unit
) {
    val locks = details.optJSONObject("locks") ?: JSONObject()
    val lockNames = listOf("link" to "لینک", "username" to "یوزرنیم", "photo" to "عکس", "video" to "ویدیو", "voice" to "ویس", "file" to "فایل", "sticker" to "استیکر", "forward" to "فوروارد", "badword" to "کلمات نامناسب")
    var commandValue by remember { mutableStateOf("") }
    var badWordValue by remember { mutableStateOf("") }
    var speakerValue by remember { mutableStateOf("") }
    Column(Modifier.fillMaxSize()) {
        Row(Modifier.fillMaxWidth().padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = onBack) { Icon(Icons.Default.ArrowBack, null, tint = TextMain) }
            Column(Modifier.weight(1f)) { Text(group.name, fontWeight = FontWeight.Bold); Text(group.id, color = Muted, fontSize = 11.sp) }
            IconButton(onClick = onRefresh) { Icon(Icons.Default.Refresh, null, tint = TextMain) }
        }
        if (error.isNotBlank()) Text(error, color = Color(0xFFF87171), modifier = Modifier.padding(horizontal = 16.dp))
        LazyColumn(contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            item { Text("قفل‌های گروه", fontWeight = FontWeight.Bold, fontSize = 18.sp) }
            items(lockNames) { (key, label) ->
                Row(Modifier.fillMaxWidth().background(SurfaceDark, RoundedCornerShape(14.dp)).padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(label, Modifier.weight(1f))
                    Switch(checked = locks.optBoolean(key), onCheckedChange = { onToggleLock(key, it) })
                }
            }
            item { Text("مدیریت اعضا", fontWeight = FontWeight.Bold, fontSize = 18.sp) }
            item {
                OutlinedTextField(commandValue, { commandValue = it }, modifier = Modifier.fillMaxWidth(), label = { Text("شناسه کاربر") }, singleLine = true)
            }
            item {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = { onCommand("ban", commandValue) }, enabled = commandValue.isNotBlank()) { Text("بن") }
                    OutlinedButton(onClick = { onCommand("unban", commandValue) }, enabled = commandValue.isNotBlank()) { Text("رفع بن") }
                    OutlinedButton(onClick = { onCommand("warn", commandValue) }, enabled = commandValue.isNotBlank()) { Text("اخطار") }
                }
            }
            item { Text("مدیریت ادمین‌ها", fontWeight = FontWeight.Bold, fontSize = 18.sp) }
            item {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                    OutlinedButton(onClick = { onCommand("add_admin", commandValue) }, enabled = commandValue.isNotBlank()) { Text("افزودن ادمین") }
                    OutlinedButton(onClick = { onCommand("remove_admin", commandValue) }, enabled = commandValue.isNotBlank()) { Text("حذف ادمین") }
                }
            }
            item { Text("کلمات غیرمجاز", fontWeight = FontWeight.Bold, fontSize = 18.sp) }
            item {
                OutlinedTextField(badWordValue, { badWordValue = it }, modifier = Modifier.fillMaxWidth(), label = { Text("کلمه") }, singleLine = true)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = { onCommand("add_badword", badWordValue); badWordValue = "" }, enabled = badWordValue.isNotBlank()) { Text("افزودن کلمه") }
                    OutlinedButton(onClick = { onCommand("remove_badword", badWordValue); badWordValue = "" }, enabled = badWordValue.isNotBlank()) { Text("حذف کلمه") }
                }
            }
            item { Text("سخنگوی گروه", fontWeight = FontWeight.Bold, fontSize = 18.sp) }
            item {
                OutlinedTextField(speakerValue, { speakerValue = it }, modifier = Modifier.fillMaxWidth(), label = { Text("کلمه|پاسخ") })
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = { onCommand("speaker_add", speakerValue); speakerValue = "" }, enabled = speakerValue.contains("|")) { Text("ثبت پاسخ") }
                    OutlinedButton(onClick = { onCommand("speaker_remove", speakerValue.substringBefore("|")); speakerValue = "" }, enabled = speakerValue.isNotBlank()) { Text("حذف کلمه") }
                }
            }
            item { Text("فهرست فعلی", fontWeight = FontWeight.Bold, fontSize = 18.sp) }
            items((details.optJSONArray("bad_words")?.let { a -> (0 until a.length()).map { a.optString(it) } } ?: emptyList())) { word ->
                Text("• $word", color = Muted)
            }
            items((details.optJSONArray("admins")?.let { a -> (0 until a.length()).map { a.optString(it) } } ?: emptyList())) { admin ->
                Text("ادمین: $admin", color = Muted)
            }
            items((details.optJSONArray("speaker")?.let { a -> (0 until a.length()).mapNotNull { a.optJSONObject(it)?.let { obj -> obj.optString("word") + " → " + (obj.optJSONArray("answers")?.optString(0) ?: "") } } } ?: emptyList())) { line ->
                Text("سخنگو: $line", color = Muted, fontSize = 12.sp)
            }
        }
    }
}

@Composable
private fun Leaderboard(items: List<RankItem>) {
    LazyColumn(contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item { Text("لیدربورد سراسری", fontWeight = FontWeight.Bold, fontSize = 20.sp) }
        if (items.isEmpty()) item { EmptyState("هنوز داده‌ای از سرور دریافت نشده است.") }
        items(items) { item ->
            Row(Modifier.fillMaxWidth().background(SurfaceDark, RoundedCornerShape(14.dp)).padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                Text("🏆", fontSize = 22.sp)
                Column(Modifier.weight(1f).padding(start = 12.dp)) {
                    Text(item.name, fontWeight = FontWeight.SemiBold)
                    Text(item.group, color = Muted, fontSize = 11.sp)
                }
                Text(item.score.toString(), color = Purple, fontWeight = FontWeight.Bold)
            }
        }
    }
}

@Composable
private fun GroupCard(group: GroupItem, onClick: (GroupItem) -> Unit) {
    Card(Modifier.fillMaxWidth().clickable { onClick(group) }, colors = CardDefaults.cardColors(containerColor = SurfaceDark), shape = RoundedCornerShape(18.dp)) {
        Column(Modifier.padding(16.dp)) {
            Text(group.name, fontWeight = FontWeight.Bold)
            Text(group.id, color = Muted, fontSize = 11.sp, modifier = Modifier.padding(top = 3.dp))
            Text("اعضا: ${group.members}   •   پیام‌ها: ${group.messages}", color = Muted, fontSize = 12.sp, modifier = Modifier.padding(top = 10.dp))
        }
    }
}

@Composable
private fun StatCard(title: String, value: String, modifier: Modifier = Modifier) {
    Card(modifier, colors = CardDefaults.cardColors(containerColor = SurfaceDark), shape = RoundedCornerShape(16.dp)) {
        Column(Modifier.padding(16.dp)) { Text(title, color = Muted, fontSize = 12.sp); Text(value, color = Purple, fontSize = 25.sp, fontWeight = FontWeight.Bold) }
    }
}

@Composable
private fun ActionTile(title: String, subtitle: String, icon: androidx.compose.ui.graphics.vector.ImageVector, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().background(SurfaceDark, RoundedCornerShape(16.dp)).clickable { onClick() }.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
        Icon(icon, null, tint = Purple, modifier = Modifier.size(28.dp))
        Column(Modifier.weight(1f).padding(start = 14.dp)) { Text(title, fontWeight = FontWeight.Bold); Text(subtitle, color = Muted, fontSize = 12.sp) }
        Icon(Icons.Default.ChevronRight, null, tint = Muted)
    }
}

@Composable
private fun EmptyState(message: String) {
    Box(Modifier.fillMaxWidth().padding(24.dp), contentAlignment = Alignment.Center) { Text(message, color = Muted) }
}

