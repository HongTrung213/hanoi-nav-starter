plugins {
    id("com.android.application")
}

android {
    namespace = "com.hanoiselfnav.app"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.hanoiselfnav.app"
        minSdk = 26
        targetSdk = 36
        versionCode = 14
        versionName = "0.13.1"
    }

    // Compressed native code: the universal APK stays under GitHub's 100 MB file limit.
    packaging { jniLibs { useLegacyPackaging = true } }

    // The universal APK installs on any phone. The others are for one processor type each.
    splits {
        abi {
            isEnable = true
            reset()
            include("arm64-v8a", "armeabi-v7a", "x86_64")
            isUniversalApk = true
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
    implementation("androidx.appcompat:appcompat:1.7.1")
    implementation("androidx.core:core-ktx:1.17.0")
    implementation("com.google.android.material:material:1.13.0")
    // OpenGL runs on every phone. -PmapRenderer=vulkan is for the emulator, whose software OpenGL cannot draw map text (maplibre-native#4625).
    implementation("org.maplibre.gl:android-sdk-${providers.gradleProperty("mapRenderer").getOrElse("opengl")}:13.8.0")
    testImplementation("junit:junit:4.13.2")
}
