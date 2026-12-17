package com.amber.eyes

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import org.json.JSONArray

/**
 * Notices from the site (server: notices.py), shown as phone notifications.
 *
 * Delivery is a pull: the app asks the portal every 15 s while it is open, and a JobScheduler job asks about every
 * 15 minutes in the background (Android's shortest period). There is no push service: the portal runs on the site
 * manager's laptop behind a tunnel. The phone sends its device ID and the room the worker picked; the portal uses
 * the room for that answer only.
 */
object NoticeCenter {
    private const val CH_URGENT = "site_holds"
    private const val CH_NORMAL = "site_updates"

    fun channels(context: Context) {
        if (Build.VERSION.SDK_INT < 26) return
        val nm = context.getSystemService(NotificationManager::class.java) ?: return
        nm.createNotificationChannel(
            NotificationChannel(CH_URGENT, "Holds and urgent messages", NotificationManager.IMPORTANCE_HIGH).apply {
                description = "Work to hold in your room, and urgent messages from the site manager"
                enableVibration(true)
            }
        )
        nm.createNotificationChannel(
            NotificationChannel(CH_NORMAL, "Decisions and retakes", NotificationManager.IMPORTANCE_DEFAULT).apply {
                description = "Decisions made about your reports, photos to retake, messages"
            }
        )
    }

    fun allowed(context: Context): Boolean =
        (Build.VERSION.SDK_INT < 33 || ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS)
            == PackageManager.PERMISSION_GRANTED) && NotificationManagerCompat.from(context).areNotificationsEnabled()

    fun post(context: Context, n: Notice) {
        if (!allowed(context)) return
        channels(context)
        val open = PendingIntent.getActivity(
            context, n.id.hashCode(),
            Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
                .putExtra(MainActivity.EXTRA_NOTICE, n.id),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val b = NotificationCompat.Builder(context, if (n.critical) CH_URGENT else CH_NORMAL)
            .setSmallIcon(R.drawable.ic_launcher_foreground)
            .setContentTitle(n.title)
            .setContentText(n.body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(n.body))
            .setPriority(if (n.critical) NotificationCompat.PRIORITY_HIGH else NotificationCompat.PRIORITY_DEFAULT)
            .setCategory(if (n.critical) NotificationCompat.CATEGORY_ALARM else NotificationCompat.CATEGORY_MESSAGE)
            .setContentIntent(open)
            .setAutoCancel(true)
        try {
            NotificationManagerCompat.from(context).notify(n.id.hashCode(), b.build())
        } catch (e: SecurityException) {
            // the permission was taken back between the check and the call
        }
    }
}

/** What the phone remembers: where it got to, what it already showed, and the recent notices for the in-app list. */
class NoticeStore(context: Context) {
    private val prefs = context.getSharedPreferences("eyes_of_amber", Context.MODE_PRIVATE)

    var cursor: Long
        get() = prefs.getLong("notice_cursor", 0L)
        set(v) { prefs.edit().putLong("notice_cursor", v).apply() }

    /** The room the cursor was for: a new room starts from 0, so its earlier holds are fetched too. */
    var cursorRoom: String
        get() = prefs.getString("notice_cursor_room", "") ?: ""
        set(v) { prefs.edit().putString("notice_cursor_room", v).apply() }

    fun list(): List<Notice> = try {
        val arr = JSONArray(prefs.getString("notices", "[]"))
        (0 until arr.length()).map { Notice.fromJson(arr.getJSONObject(it)) }
    } catch (e: Exception) {
        emptyList()
    }

    /** Merges fresh copies in (a hold may have cleared since), newest first, at most [KEEP]. */
    fun merge(fresh: List<Notice>): List<Notice> {
        val byId = LinkedHashMap<String, Notice>()
        list().forEach { byId[it.id] = it }
        fresh.forEach { n -> byId[n.id] = n.copy(seen = n.seen || byId[n.id]?.seen == true) }
        val out = byId.values.sortedByDescending { it.seq }.take(KEEP)
        prefs.edit().putString("notices", JSONArray(out.map { it.toJson() }).toString()).apply()
        return out
    }

    fun markSeen(id: String): List<Notice> = merge(list().filter { it.id == id }.map { it.copy(seen = true) })

    fun clear() {
        prefs.edit().remove("notices").remove("notice_cursor").remove("notice_cursor_room").apply()
    }

    companion object {
        const val KEEP = 40
    }
}

object NoticeSync {
    private val lock = Any()

    /**
     * Asks the portal for anything new and shows a notification for each notice this phone hasn't had before.
     * After a room change (or the first sync) earlier notices arrive in one go: only the holds still open buzz,
     * the rest go quietly into the list. Returns the stored list, newest first. Throws PortalError when offline.
     */
    fun run(context: Context): List<Notice> = synchronized(lock) {
        val prefs = context.getSharedPreferences("eyes_of_amber", Context.MODE_PRIVATE)
        val base = prefs.getString("base", null) ?: return emptyList()
        val project = prefs.getString("project", null) ?: "alpha-l3"
        val device = prefs.getString("device_id", null) ?: return emptyList()
        val room = prefs.getString("zone", "") ?: ""
        val store = NoticeStore(context)
        val catchingUp = store.cursorRoom != room || store.cursor == 0L  // first sync, or a new room
        var after = if (store.cursorRoom != room) 0L else store.cursor
        val known = store.list().map { it.id }.toHashSet()
        val fresh = ArrayList<Notice>()
        val client = PortalClient(base)
        for (page in 0 until 5) {  // at most 250 per sync; the rest come next time
            val got = client.notices(project, device, room.ifBlank { null }, after)
            fresh += got.notices
            val more = got.notices.size >= 50 && got.cursor > after
            after = maxOf(after, got.cursor)
            if (!more) break
        }
        val cursor = maxOf(after, fresh.maxOfOrNull { it.seq } ?: 0L)
        for (n in fresh) {
            if (n.id in known || n.seen) continue
            if (n.kind == "stop" && !n.stillOpen) continue  // cleared before this phone heard of it
            if (catchingUp && n.kind != "stop") continue  // older news goes quietly into the list
            NoticeCenter.post(context, n)
        }
        store.cursor = cursor
        store.cursorRoom = room
        store.merge(fresh)
    }
}

/** The background check: about every 15 minutes, only with a network, kept across restarts. */
class NoticeJob : JobService() {
    override fun onStartJob(params: JobParameters): Boolean {
        Thread {
            try {
                val n = NoticeSync.run(applicationContext).size
                Log.i("EyesOfAmber", "background notice check done ($n kept)")
            } catch (e: Exception) {
                // offline, Battery Saver (no network in the background), or the portal link changed: next period
                Log.w("EyesOfAmber", "background notice check failed: ${e.message}")
            }
            jobFinished(params, false)
        }.start()
        return true
    }

    override fun onStopJob(params: JobParameters): Boolean = true

    companion object {
        private const val JOB_ID = 3304

        fun schedule(context: Context) {
            val js = context.getSystemService(JobScheduler::class.java) ?: return
            if (js.allPendingJobs.any { it.id == JOB_ID }) return
            val job = JobInfo.Builder(JOB_ID, ComponentName(context, NoticeJob::class.java))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setPeriodic(15 * 60 * 1000L)
                .setPersisted(true)
                .build()
            try {
                js.schedule(job)
            } catch (e: Exception) {
                // the in-app check still runs while the app is open
            }
        }

        fun cancel(context: Context) {
            context.getSystemService(JobScheduler::class.java)?.cancel(JOB_ID)
        }
    }
}
