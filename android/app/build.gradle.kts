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
    }

    // Two apps from the same code, each with its own map data (src/<area>/assets) and its own version: TrGIS (north) and TrGIS2 (south).
    // The workflow reads the versions from these lines. Code 23 went out once for both as 0.20.0, so the next TrGIS needs 24 or more.
    flavorDimensions += "area"
    productFlavors {
        create("north") { dimension = "area"; versionCode = 22; versionName = "0.19.0" }
        create("south") { dimension = "area"; applicationIdSuffix = ".south"; versionCode = 24; versionName = "1.0.0" }
    }

    // Read in place from the APK, so they are not on the phone twice.
    androidResources { noCompress += listOf("nav", "tiles") }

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
    // The version MapLibre fetches tiles with. Tiles.java answers those requests.
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    // Speech engine, downloaded by scripts/get_voice.py.
    implementation(files("libs/sherpa-onnx.aar"))
    testImplementation("junit:junit:4.13.2")
}
