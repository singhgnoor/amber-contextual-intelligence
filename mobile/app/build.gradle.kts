plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.compose)
}

android {
    namespace = "com.amber.eyes"
    compileSdk {
        version = release(37)
    }

    defaultConfig {
        applicationId = "com.amber.eyes"
        minSdk = 26
        targetSdk = 37
        versionCode = 3
        versionName = "1.2"
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    buildFeatures {
        compose = true
    }
    // PhotoGateTest reads the sample photos from the backend's project folder
    testOptions.unitTests.all { it.systemProperty("amber.photos", rootProject.file("../backend/projects/alpha-l3/photos").absolutePath) }
}

dependencies {
    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.activity.compose)
    implementation(libs.androidx.compose.material3)
    implementation(libs.androidx.compose.ui)
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.lifecycle.viewmodel.compose)
    implementation(libs.kotlinx.coroutines.android)
    implementation(libs.gms.code.scanner)
    testImplementation(libs.junit)
}

// `gradlew shareApk` builds the app and puts it where the portal hands it to workers: <portal>/app.apk
// (backend setting AMBER_APK_PATH, default mobile/dist/eyes-of-amber.apk). Debug-signed, for sideloading on site.
tasks.register<Copy>("shareApk") {
    dependsOn("assembleDebug")
    from(layout.buildDirectory.file("outputs/apk/debug/app-debug.apk"))
    into(rootProject.layout.projectDirectory.dir("dist"))
    rename { "eyes-of-amber.apk" }
}
