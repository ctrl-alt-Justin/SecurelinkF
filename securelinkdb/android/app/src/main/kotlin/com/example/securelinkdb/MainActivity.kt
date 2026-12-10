package com.example.securelinkdb

import android.content.ContentValues
import android.content.Intent
import android.media.MediaScannerConnection
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.io.File
import java.io.FileOutputStream

class MainActivity : FlutterActivity() {
    companion object {
        private const val NATIVE_SHARE_CHANNEL = "securelink/native_share"
        private const val BLE_KEEPALIVE_CHANNEL = "securelink/ble_keepalive"
    }

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, BLE_KEEPALIVE_CHANNEL)
            .setMethodCallHandler { call, result ->
                when (call.method) {
                    "start" -> {
                        val pinName = call.argument<String>("pinName") ?: "SecureLink Pin"
                        try {
                            val svcIntent = Intent(this, BleKeepAliveService::class.java).apply {
                                action = BleKeepAliveService.ACTION_START
                                putExtra(BleKeepAliveService.EXTRA_PIN_NAME, pinName)
                            }
                            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                                startForegroundService(svcIntent)
                            } else {
                                startService(svcIntent)
                            }
                            result.success(true)
                        } catch (_: Exception) {
                            result.success(false)
                        }
                    }

                    "stop" -> {
                        try {
                            val svcIntent = Intent(this, BleKeepAliveService::class.java).apply {
                                action = BleKeepAliveService.ACTION_STOP
                            }
                            stopService(svcIntent)
                            result.success(true)
                        } catch (_: Exception) {
                            result.success(false)
                        }
                    }

                    "moveToBackground" -> {
                        try {
                            result.success(moveTaskToBack(true))
                        } catch (_: Exception) {
                            result.success(false)
                        }
                    }

                    else -> result.notImplemented()
                }
            }
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, NATIVE_SHARE_CHANNEL)
            .setMethodCallHandler { call, result ->
                when (call.method) {
                    "shareText" -> {
                        val subject = call.argument<String>("subject") ?: "SecureLink Incident Dossier"
                        val text = call.argument<String>("text") ?: ""
                        try {
                            val sendIntent = Intent(Intent.ACTION_SEND).apply {
                                type = "text/plain"
                                putExtra(Intent.EXTRA_SUBJECT, subject)
                                putExtra(Intent.EXTRA_TEXT, text)
                            }
                            val chooser = Intent.createChooser(sendIntent, subject)
                            chooser.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                            startActivity(chooser)
                            result.success(true)
                        } catch (e: Exception) {
                            result.error("SHARE_ERROR", e.message, null)
                        }
                    }

                    "saveImage" -> {
                        val filename = call.argument<String>("filename") ?: "securelink_snapshot.jpg"
                        val bytes = call.argument<ByteArray>("bytes")
                        if (bytes == null || bytes.isEmpty()) {
                            result.error("INVALID_ARGS", "Missing JPEG image bytes", null)
                            return@setMethodCallHandler
                        }
                        try {
                            val savedLocation = saveJpegToGallery(filename, bytes)
                            result.success(savedLocation)
                        } catch (e: Exception) {
                            result.error("SAVE_IMAGE_ERROR", e.message, null)
                        }
                    }

                    else -> result.notImplemented()
                }
            }
    }

    private fun saveJpegToGallery(filename: String, bytes: ByteArray): String {
        val safeName = if (filename.lowercase().endsWith(".jpg") || filename.lowercase().endsWith(".jpeg")) {
            filename
        } else {
            "$filename.jpg"
        }

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val resolver = applicationContext.contentResolver
            val contentValues = ContentValues().apply {
                put(MediaStore.MediaColumns.DISPLAY_NAME, safeName)
                put(MediaStore.MediaColumns.MIME_TYPE, "image/jpeg")
                put(MediaStore.MediaColumns.RELATIVE_PATH, "${Environment.DIRECTORY_PICTURES}/SecureLink")
                put(MediaStore.MediaColumns.IS_PENDING, 1)
            }
            val uri = resolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, contentValues)
                ?: throw IllegalStateException("Unable to create MediaStore image entry")
            resolver.openOutputStream(uri)?.use { stream ->
                stream.write(bytes)
                stream.flush()
            } ?: throw IllegalStateException("Unable to open MediaStore output stream")
            contentValues.clear()
            contentValues.put(MediaStore.MediaColumns.IS_PENDING, 0)
            resolver.update(uri, contentValues, null, null)
            return uri.toString()
        }

        @Suppress("DEPRECATION")
        val targetDir = File(
            Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS),
            "SecureLink",
        )
        if (!targetDir.exists()) {
            targetDir.mkdirs()
        }
        val outFile = File(targetDir, safeName)
        FileOutputStream(outFile).use { fos ->
            fos.write(bytes)
            fos.flush()
        }
        MediaScannerConnection.scanFile(
            applicationContext,
            arrayOf(outFile.absolutePath),
            arrayOf("image/jpeg"),
            null,
        )
        return outFile.absolutePath
    }
}
