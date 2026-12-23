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
        versionCode = 16
        versionName = "0.15.0"
    }

    // Compressed native code keeps the download small.
    packaging { jniLibs { useLegacyPackaging = true } }

    // One APK per processor type: arm64-v8a for phones since about 2016, armeabi-v7a for older ones, x86_64 for the emulator.
    splits {
        abi {
            isEnable = true
            reset()
            include("arm64-v8a", "armeabi-v7a", "x86_64")
            isUniversalApk = false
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
    // Speech engine, downloaded by scripts/get_voice.py.
    implementation(files("libs/sherpa-onnx.aar"))
    testImplementation("junit:junit:4.13.2")
}
