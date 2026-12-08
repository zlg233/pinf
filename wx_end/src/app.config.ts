export default defineAppConfig({
  pages: [
    'pages/index/index',
    'pages/classroom/index',
    'pages/qa/index',
    'pages/profile/index',
    'pages/login/index',
    'pages/set-password/index',
    'pages/terms/index',
    'pages/privacy/index',
    'pages/appointments/index',
    'pages/article-detail/index',
    'pages/video-detail/index',
    'pages/admin-content/index',
  ],
  subpackages: [
    {
      root: 'pages/growth',
      pages: ['index'],
    },
    {
      root: 'pages/care-plan',
      pages: ['index'],
    },
  ],
  preloadRule: {
    'pages/index/index': {
      network: 'all',
      packages: ['pages/growth', 'pages/care-plan'],
    },
  },
  window: {
    backgroundTextStyle: 'dark',
    navigationBarBackgroundColor: '#FFF9F5',
    navigationBarTitleText: '萌芽护航',
    navigationBarTextStyle: 'black',
    backgroundColor: '#FFF9F5',
  },
  tabBar: {
    color: '#A0918B',
    selectedColor: '#D96B58',
    backgroundColor: '#FFFEFC',
    borderStyle: 'white',
    list: [
      {
        pagePath: 'pages/index/index',
        text: '首页',
        iconPath: 'assets/tabbar/home.png',
        selectedIconPath: 'assets/tabbar/home-active.png',
      },
      {
        pagePath: 'pages/classroom/index',
        text: '课堂',
        iconPath: 'assets/tabbar/classroom.png',
        selectedIconPath: 'assets/tabbar/classroom-active.png',
      },
      {
        pagePath: 'pages/profile/index',
        text: '我的',
        iconPath: 'assets/tabbar/profile.png',
        selectedIconPath: 'assets/tabbar/profile-active.png',
      },
    ],
  },
});
